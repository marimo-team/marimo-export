"""Async HTTP client for a Host Protocol v1 server and its notebook runtimes."""

from __future__ import annotations

import ipaddress
import math
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import AbstractAsyncContextManager, asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.cookiejar import CookieJar, DefaultCookiePolicy
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeVar, cast
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4

import anyio
import httpx
import msgspec

from marimo_export._sse import SSEError, SSEParser, SSESizeError

from ._connection import Connection, HostError, closed

if TYPE_CHECKING:
    from marimo_export.values import Rules, Size, Transform

    from ._adapters import HostAdapter, HostDrivers
    from ._discovery import HostRecord
    from ._values import MediaHandle, Revision, ValueRead

_T = TypeVar("_T")

_API = "/api/marimo/v1"
DEFAULT_MEDIA_BYTES = 64 * 1024 * 1024
TESTED_HOST = "Tested with marimo 0.26.0."
DEFAULT_EVENT_BYTES = 40 * 1024 * 1024
_SNAPSHOT_LIMIT = 128 * 1024 * 1024
_FORBIDDEN_HEADERS = {"authorization", "host", "cookie", "proxy-authorization", "content-length"}
_MIN_RETRY_DELAY = 0.25
_MAX_RETRY_DELAY = 8.0


@dataclass(frozen=True, slots=True)
class HostEvent:
    kind: str
    data: dict[str, Any]
    id: str | None = None


@dataclass(frozen=True, slots=True)
class HostCapabilities:
    """The operations a host offers, and the subset one notebook permits."""

    offered: frozenset[str]
    permitted: frozenset[str]


@dataclass(frozen=True, slots=True)
class ProjectCopy:
    """An owned host's private project copy and the notebooks it opened there."""

    source: Path
    root: Path
    files: Mapping[str, Path]


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _retry_delay(value: str | None, attempt: int) -> float:
    """Return the wait a `Retry-After` value asks for, or a capped backoff without one.

    A zero or past `Retry-After` still waits `_MIN_RETRY_DELAY`, so a host
    that asks for an immediate retry is not sent back-to-back requests.
    """
    if value is not None:
        value = value.strip()
        if value.isascii() and value.isdecimal():
            return max(float(value), _MIN_RETRY_DELAY)
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            when = None
        if when is not None and when.tzinfo is not None:
            wait = (when - datetime.now(timezone.utc)).total_seconds()
            return max(wait, _MIN_RETRY_DELAY)
    return min(2.0**attempt, _MAX_RETRY_DELAY)


def segment(value: str) -> str:
    if not isinstance(value, str) or not value or value in {".", ".."}:
        raise ValueError("A host resource id must be a nonempty URL segment.")
    return quote(value, safe="")


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise HostError("invalid-response", "Expected a JSON object in the host response.")
    return value


def _json(data: bytes | str) -> dict[str, Any]:
    try:
        return _object(msgspec.json.decode(data))
    except msgspec.DecodeError as error:
        raise HostError("invalid-response", "The host returned invalid JSON.") from error


def _operations(record: dict[str, Any]) -> frozenset[str]:
    names = record.get("operations")
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise HostError("unsupported-protocol", "The v1 catalog has an invalid operations list.")
    return frozenset(names)


def byte_limit(value: int) -> int:
    if type(value) is not int or not 0 <= value <= 2**53 - 1:
        raise ValueError("The byte limit must be a nonnegative safe integer.")
    return value


async def _bytes(response: httpx.Response, limit: int) -> bytes:
    data = bytearray()
    async for chunk in response.aiter_bytes():
        if len(data) + len(chunk) > limit:
            raise HostError("too-large", "The host response exceeded its byte limit.")
        data.extend(chunk)
    return bytes(data)


async def frames(
    response: httpx.Response, max_event_bytes: int = DEFAULT_EVENT_BYTES
) -> AsyncIterator[HostEvent]:
    """Decode a host or editor SSE stream, preserving its event cursors."""

    parser = SSEParser(max_event_bytes)
    try:
        async for chunk in response.aiter_bytes():
            for event in parser.feed(chunk):
                yield HostEvent(event.event, _json(event.data), event.id)
        for event in parser.close():
            yield HostEvent(event.event, _json(event.data), event.id)
    except SSESizeError as error:
        raise HostError(
            "too-large", f"A host event exceeds the {max_event_bytes}-byte limit."
        ) from error
    except SSEError as error:
        raise HostError("invalid-response", str(error)) from error


def file_length(path: str) -> int | None:
    """Return the byte length a notebook file path declares.

    A `public/` path declares no length and returns None. An `@file/` path
    names one virtual file as `@file/<length>-<name>` and returns `<length>`.
    Any other path raises `ValueError`.
    """

    if not isinstance(path, str):
        raise TypeError("A notebook file path must be a string.")
    parts = path.split("/")
    if (
        len(parts) < 2
        or parts[0] not in {"public", "@file"}
        or any(part in {"", ".", ".."} for part in parts)
        or any(ch in "\\:#?%" or ord(ch) < 32 or ord(ch) == 127 for ch in path)
    ):
        raise ValueError("Expected a relative notebook public or virtual file path.")
    if parts[0] == "public":
        return None
    length, dash, name = parts[1].partition("-")
    if (
        len(parts) != 2
        or not dash
        or not name
        or not length.isascii()
        or not length.isdecimal()
        or len(length) > 20
    ):
        raise ValueError("Invalid marimo virtual file name.")
    return int(length)


async def _raise_for_status(reply: httpx.Response) -> None:
    if reply.is_success:
        return
    code = {
        400: "invalid-request",
        401: "unauthorized",
        403: "forbidden",
        404: "not-found",
        406: "not-acceptable",
        409: "conflict",
        413: "too-large",
        501: "unsupported-operation",
        503: "unavailable",
    }.get(reply.status_code, "host-error")
    problem = None
    if reply.headers.get("content-type", "").split(";")[0] == "application/problem+json":
        raw = await _bytes(reply, 65536)
        with suppress(HostError):
            item = _json(raw)
            kind = item.get("type")
            if (
                isinstance(kind, str)
                and kind
                and isinstance(item.get("title"), str)
                and item["title"]
                and type(item.get("status")) is int
                and item["status"] == reply.status_code
                and ("detail" not in item or isinstance(item["detail"], str))
            ):
                problem = item
            if isinstance(kind, str) and kind.startswith("urn:marimo:problem:"):
                code = kind.removeprefix("urn:marimo:problem:")
    raise HostError(
        code,
        f"The host returned HTTP {reply.status_code} ({code}).",
        status=reply.status_code,
        problem=problem,
    )


def _record(events: Sequence[HostEvent], kind: str, id: str | None = None) -> dict[str, Any]:
    for frame in events:
        if frame.kind == kind:
            value = _object(frame.data.get(kind))
            if id is None or value.get("id") == id:
                return value
    if kind == "host":
        raise HostError("invalid-response", "The catalog is missing its host record.")
    raise HostError("not-found", f"The host snapshot contains no matching {kind}.")


def _validate_operations(operations: Collection[str]) -> None:
    if isinstance(operations, str) or any(not isinstance(op, str) or not op for op in operations):
        raise ValueError("operations must be a collection of operation names.")


def _projects(catalog: Sequence[HostEvent]) -> dict[Any, dict[str, Any]]:
    return {
        row["id"]: row
        for frame in catalog
        if frame.kind == "project"
        for row in [_object(frame.data.get("project"))]
    }


def _catalog_files(
    catalog: Sequence[HostEvent], projects: Mapping[Any, dict[str, Any]] | None = None
) -> Iterator[tuple[dict[str, Any], Path]]:
    if projects is None:
        projects = _projects(catalog)
    for frame in catalog:
        if frame.kind != "notebook":
            continue
        book = _object(frame.data.get("notebook"))
        root = projects.get(book.get("project_id"), {}).get("root")
        member = book.get("path")
        if (
            isinstance(root, str)
            and Path(root).is_absolute()
            and isinstance(member, str)
            and not Path(member).anchor
            and ".." not in Path(member).parts
        ):
            yield book, Path(root) / member


class HostClient:
    """Connect to a host API URL with its bearer and optional editor credential.

    The URL uses `https`, or `http` on a loopback address. A cleartext `http`
    URL on another address exposes the credentials to the network and needs
    `allow_insecure_http=True`. The client never follows redirects. A
    loopback host ignores the proxy and CA environment variables, and any
    other host honors them.

    `timeout` bounds each request, including the retries of a request the
    host answers with 503. `name` is the label the host published in its
    discovery record, such as `marimo`, or None for a host configured by
    URL. `adapters` and `drivers` join every driver resolution for this
    client, as `resolve_drivers` describes.
    """

    def __init__(
        self,
        api_url: str,
        token: str,
        *,
        access_token: str | None = None,
        timeout: float = 30.0,
        key_factory: Callable[[], str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        adapters: Iterable[HostAdapter] = (),
        drivers: HostDrivers | None = None,
        name: str | None = None,
        allow_insecure_http: bool = False,
    ) -> None:
        url = urlsplit(api_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.port == 0
            or url.query
            or url.fragment
            or "\\" in api_url
            or any(c.isspace() or not c.isprintable() for c in api_url)
            or any(s in {".", ".."} for s in unquote(url.path).split("/"))
        ):
            raise ValueError(
                "The host API URL must be an http or https URL without credentials, "
                "a query, a fragment, or dot segments."
            )
        loopback = _loopback(url.hostname)
        if url.scheme == "http" and not loopback and not allow_insecure_http:
            raise ValueError(
                "A host API URL outside loopback must use https. Over http, the host "
                "credentials would cross the network in cleartext."
            )
        for credential in (token, access_token):
            if credential is not None and (
                not credential or not credential.isascii() or not credential.isprintable()
            ):
                raise ValueError("Host credentials must be nonempty HTTP header values.")
        if not token:
            raise ValueError("The host bearer token is required.")
        self.api_url = api_url.rstrip("/")
        if access_token is not None and not self.api_url.endswith(_API):
            raise ValueError(f"Editor access needs an API URL ending in {_API}.")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive and finite")
        self.timeout = timeout
        # marimo serves its editor and notebook files from the origin of an
        # API mounted at /api/marimo/v1. Another API path names no such origin.
        self._root = self.api_url.removesuffix(_API) if self.api_url.endswith(_API) else None
        self._token = token
        self._access = access_token
        self.new_key = key_factory or (lambda: uuid4().hex)
        self._connection = Connection(
            httpx.AsyncClient(
                transport=transport,
                follow_redirects=False,
                trust_env=not loopback,
                headers={"Accept-Encoding": "identity"},
                cookies=CookieJar(DefaultCookiePolicy(allowed_domains=[])),
            )
        )
        self.adapters: tuple[HostAdapter, ...] = tuple(adapters)
        self.drivers = drivers
        self.name = name
        self._shared: dict[object, object] = {}
        self._copy: ProjectCopy | None = None
        # open -> closing -> closed. Closing refuses new runs, waits for the
        # submissions in flight, and cancels the runs this client submitted and
        # has not seen end. Requests still flow until the phase is closed.
        self._phase: Literal["open", "closing", "closed"] = "open"
        self._submitting: set[anyio.Event] = set()
        self._runs: dict[str, str] = {}
        self._close_done = anyio.Event()

    def owns(self, notebook_id: str) -> bool:
        """Return whether this client owns the active private copy of this notebook."""
        copy = self._copy
        path = copy.files.get(notebook_id) if copy is not None else None
        return (
            self._phase == "open"
            and copy is not None
            and path is not None
            and path.is_file()
            and path.resolve().is_relative_to(copy.root)
        )

    @classmethod
    def from_record(
        cls,
        record: HostRecord,
        *,
        access_token: str | None = None,
        timeout: float = 30.0,
        adapters: Iterable[HostAdapter] = (),
        drivers: HostDrivers | None = None,
    ) -> HostClient:
        return cls(
            record.url,
            record.token,
            access_token=access_token,
            timeout=timeout,
            adapters=adapters,
            drivers=drivers,
            name=record.name,
        )

    def shared(self, key: object, factory: Callable[[], _T]) -> _T:
        """Return the connection-scoped object stored under `key`, creating it once.

        Drivers keep state that must outlive one resolution here, such as
        idempotency receipts. On close the client calls each object's
        `aclose()` or `close()`.
        """
        if self._phase == "closed":
            raise closed()
        if key not in self._shared:
            self._shared[key] = factory()
        return cast("_T", self._shared[key])

    @property
    def _tested(self) -> str:
        # The tested release applies to a host that discovery names marimo.
        return f" {TESTED_HOST}" if self.name == "marimo" else ""

    @property
    def editor_access(self) -> bool:
        return self._access is not None

    @property
    def editor_url(self) -> str | None:
        """The link that opens this host's marimo editor, or None without editor access."""

        if self._access is None or self._root is None:
            return None
        return f"{self._root}/?access_token={quote(self._access, safe='')}"

    async def __aenter__(self) -> HostClient:
        if self._phase != "open":
            raise HostError("closed", "The host client is closed.")
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        with anyio.CancelScope(shield=True):
            if self._phase != "open":
                await self._close_done.wait()
                return
            self._phase = "closing"
            try:
                try:
                    await self._cancel_runs()
                finally:
                    self._phase = "closed"
                    try:
                        await self._close_shared()
                    finally:
                        await self._connection.aclose()
            finally:
                self._close_done.set()

    async def _close_shared(self) -> None:
        shared, self._shared = tuple(self._shared.values()), {}
        for item in reversed(shared):
            with suppress(Exception):
                aclose, close = getattr(item, "aclose", None), getattr(item, "close", None)
                if callable(aclose):
                    await aclose()
                elif callable(close):
                    close()

    async def _cancel_runs(self) -> None:
        # A submission in flight may have started a run whose ID is still on its way.
        for done in tuple(self._submitting):
            await done.wait()
        async with anyio.create_task_group() as group:
            for run_id, notebook_id in tuple(self._runs.items()):
                group.start_soon(self._cancel_quietly, notebook_id, run_id)

    async def _cancel_quietly(self, notebook_id: str, run_id: str) -> None:
        with anyio.move_on_after(min(2, self.timeout)), suppress(HostError):
            await self.cancel(notebook_id, run_id)

    async def _submit(self, notebook_id: str, route: str, body: object, key: str) -> dict[str, Any]:
        """Submit a run and register it until it ends, is cancelled, or the client closes.

        The submission is shielded so that a cancelled caller still learns the
        ID of a run the host accepted, and can cancel it.
        """

        if self._phase != "open":
            raise closed()
        done = anyio.Event()
        self._submitting.add(done)
        try:
            with anyio.CancelScope(shield=True):
                accepted = await self.request("POST", route, body=body, key=key)
                run_id = accepted.get("id")
                if not isinstance(run_id, str):
                    raise HostError("invalid-response", "The host accepted a run without an ID.")
                self._runs[run_id] = notebook_id
        finally:
            self._submitting.discard(done)
            done.set()
        return accepted

    def _ended(self, run_id: str) -> None:
        self._runs.pop(run_id, None)

    def _end_completed(self, notebook_id: str | None, run: object) -> None:
        # Runs are addressed per notebook, so only the run's own notebook stream
        # ends it. Malformed rows pass through to the caller unchanged.
        if not isinstance(run, dict):
            return
        run_id, state = run.get("id"), run.get("state")
        if (
            isinstance(run_id, str)
            and isinstance(state, dict)
            and state.get("status") == "completed"
            and self._runs.get(run_id) == notebook_id
        ):
            self._ended(run_id)

    @asynccontextmanager
    async def forward(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | Sequence[tuple[str, str]] | None = None,
        body: bytes | None = None,
        editor: bool = False,
        headers: Mapping[str, str] | Sequence[tuple[str, str]] | None = None,
    ) -> AsyncGenerator[httpx.Response, None]:
        """Forward bytes to a same-origin route and stream the upstream status, headers and body."""

        if self._phase == "closed":
            raise HostError("closed", "The host client is closed.")
        parts = urlsplit(path)
        if (
            parts.scheme
            or parts.netloc
            or parts.query
            or parts.fragment
            or "\\" in unquote(path)
            or any(p in {".", ".."} for p in unquote(path).split("/"))
        ):
            raise ValueError("Use a route relative to the host, with query parameters in params.")
        supplied = httpx.Headers(headers or {})
        if _FORBIDDEN_HEADERS.intersection(name.lower() for name in supplied):
            raise ValueError("Transport credentials and routing headers belong to the host client.")
        bearer = self._access if editor else self._token
        root = self._root if editor else self.api_url
        if bearer is None or root is None:
            raise HostError("unsupported-operation", "Editor access requires a site access token.")
        supplied["Authorization"] = f"Bearer {bearer}"
        url = root + "/" + path.lstrip("/")
        query = params if params is None or isinstance(params, Mapping) else tuple(params)
        request = self._connection.client.build_request(
            method, url, params=query, headers=supplied, content=body, timeout=self.timeout
        )
        try:
            async with self._connection.stream(request) as reply:
                yield reply
        except httpx.TimeoutException as error:
            raise HostError("timeout", "The host operation timed out.") from error
        except httpx.HTTPError as error:
            raise HostError("connection-failed", "The host connection failed.") from error

    @asynccontextmanager
    async def response(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: object | None = None,
        key: str | None = None,
        editor: bool = False,
        headers: Mapping[str, str] | None = None,
    ) -> AsyncGenerator[httpx.Response, None]:
        """Stream a same-origin request. Editor routes use the editor credential.

        The response headers arrive within `timeout`, retries included. A GET,
        or a request with an idempotency key in `key` or `headers`, that the
        host answers with 503 goes out again with the same key after the
        host's `Retry-After`, while the retry can start within `timeout`. An
        accepted response body, such as an event stream, has no deadline.
        """

        supplied = httpx.Headers(headers or {})
        if key is not None:
            supplied["Idempotency-Key"] = key
        content = None
        if body is not None:
            content = body if isinstance(body, bytes) else msgspec.json.encode(body)
            supplied.setdefault("Content-Type", "application/json")
        retryable = "Idempotency-Key" in supplied or method.upper() == "GET"
        deadline = anyio.current_time() + self.timeout
        attempt = 0
        while True:
            delay = None
            with anyio.CancelScope(deadline=deadline) as acquiring:
                async with self.forward(
                    method, path, params=params, headers=supplied, body=content, editor=editor
                ) as reply:
                    # The deadline bounds the wait for headers. The body
                    # streams for as long as the caller reads it.
                    acquiring.deadline = math.inf
                    if reply.status_code == 503 and retryable:
                        delay = _retry_delay(reply.headers.get("Retry-After"), attempt)
                        if anyio.current_time() + delay >= deadline:
                            delay = None
                    if delay is None:
                        await _raise_for_status(reply)
                        yield reply
                        return
            if acquiring.cancelled_caught:
                raise HostError("timeout", "The host request timed out.")
            assert delay is not None
            attempt += 1
            await anyio.sleep(delay)

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: object | None = None,
        key: str | None = None,
        editor: bool = False,
        headers: Mapping[str, str] | None = None,
        max_bytes: int = DEFAULT_EVENT_BYTES,
    ) -> dict[str, Any]:
        """Read one bounded JSON response, raising HostError for a problem response."""

        byte_limit(max_bytes)
        try:
            with anyio.fail_after(self.timeout):
                async with self.response(
                    method, path, params=params, body=body, key=key, editor=editor, headers=headers
                ) as reply:
                    return _json(await _bytes(reply, max_bytes))
        except TimeoutError as error:
            raise HostError("timeout", "The host request timed out.") from error

    def events(
        self,
        notebook_id: str,
        *,
        kinds: Collection[str] = (),
        cursor: str | None = None,
        run_id: str | None = None,
        headers: Mapping[str, str] | None = None,
        max_event_bytes: int = DEFAULT_EVENT_BYTES,
    ) -> AbstractAsyncContextManager[AsyncIterator[HostEvent]]:
        """Stream a notebook's snapshot records through `ready`, then its changes.

        Records of every kind, including namespaced custom events, arrive as
        the host sent them. `kinds` filters them on the host.
        """
        return self._events(
            notebook_id,
            kinds=kinds,
            cursor=cursor,
            run_id=run_id,
            headers=headers,
            max_event_bytes=max_event_bytes,
        )

    def catalog_events(
        self,
        *,
        kinds: Collection[str] = (),
        cursor: str | None = None,
        headers: Mapping[str, str] | None = None,
        max_event_bytes: int = DEFAULT_EVENT_BYTES,
    ) -> AbstractAsyncContextManager[AsyncIterator[HostEvent]]:
        """Stream the host catalog's host, project, and notebook records, then its changes."""
        return self._events(
            None, kinds=kinds, cursor=cursor, headers=headers, max_event_bytes=max_event_bytes
        )

    @asynccontextmanager
    async def _events(
        self,
        notebook_id: str | None,
        *,
        kinds: Collection[str] = (),
        cursor: str | None = None,
        run_id: str | None = None,
        headers: Mapping[str, str] | None = None,
        max_event_bytes: int = DEFAULT_EVENT_BYTES,
    ) -> AsyncGenerator[AsyncIterator[HostEvent], None]:
        if byte_limit(max_event_bytes) == 0:
            raise ValueError("The event byte limit must be positive.")
        path = "events" if notebook_id is None else f"notebooks/{segment(notebook_id)}/events"
        params = {"kinds": ",".join(kinds)} if kinds else {}
        if run_id is not None:
            if notebook_id is None:
                raise ValueError("run_id requires a notebook stream.")
            params["run_id"] = run_id
        request_headers = httpx.Headers(headers or {})
        request_headers["Accept"] = "text/event-stream"
        if notebook_id is not None and "Marimo-Attachment-Identity" not in request_headers:
            request_headers["Marimo-Attachment-Identity"] = self.new_key()
        if cursor is not None:
            request_headers["Last-Event-ID"] = cursor
        async with self.response("GET", path, params=params, headers=request_headers) as reply:
            if reply.headers.get("content-type", "").split(";")[0] != "text/event-stream":
                raise HostError("invalid-response", "Expected a server-sent event stream.")

            async def active_events() -> AsyncIterator[HostEvent]:
                async for event in frames(reply, max_event_bytes):
                    if self._phase == "closed":
                        raise closed()
                    if self._runs and event.kind == "run":
                        self._end_completed(notebook_id, event.data.get("run"))
                    yield event

            yield active_events()

    async def snapshot(
        self,
        notebook_id: str | None = None,
        *,
        kinds: Collection[str] = (),
        max_bytes: int = _SNAPSHOT_LIMIT,
    ) -> tuple[HostEvent, ...]:
        """Return snapshot records through ready, including its resume cursor."""

        byte_limit(max_bytes)
        snapshot: list[HostEvent] = []
        size = 0
        try:
            with anyio.fail_after(self.timeout):
                async with self._events(
                    notebook_id, kinds=kinds, max_event_bytes=max(DEFAULT_EVENT_BYTES, max_bytes)
                ) as stream:
                    async for event in stream:
                        if event.kind == "reset":
                            raise HostError("reset", "The host reset the initial snapshot.")
                        size += len(msgspec.json.encode(event.data))
                        if size > max_bytes or len(snapshot) >= 100_000:
                            raise HostError(
                                "too-large", "The host snapshot exceeded its size limit."
                            )
                        snapshot.append(event)
                        if event.kind == "ready":
                            return tuple(snapshot)
        except TimeoutError as error:
            raise HostError("timeout", "The host snapshot timed out.") from error
        raise HostError("invalid-response", "The host ended its snapshot before ready.")

    async def resolve(self, path: Path) -> str | None:
        catalog = await self.snapshot(kinds=("project", "notebook"))
        target = path.resolve()
        copy = self._copy
        if (
            copy is not None
            and target.is_relative_to(copy.source)
            and not target.is_relative_to(copy.root)
        ):
            target = (copy.root / target.relative_to(copy.source)).resolve()
        return next(
            (book["id"] for book, file in _catalog_files(catalog) if file.resolve() == target),
            None,
        )

    async def notebook_files(self) -> tuple[Path, ...]:
        """Return each catalog notebook's file and the authored file of each copied notebook.

        For a notebook this client opened in a private copy, the result lists
        both the file the host serves and the author's file it was copied from.
        """
        catalog = await self.snapshot(kinds=("project", "notebook"))
        copy = self._copy
        files = []
        for book, path in _catalog_files(catalog):
            files.append(path)
            member = copy.files.get(book["id"]) if copy is not None else None
            if copy is not None and member is not None:
                files.append(copy.source / member.relative_to(copy.root))
        return tuple(files)

    async def _opened_files(
        self, served: Path, directory: bool, operations: Collection[str]
    ) -> dict[str, Path]:
        # A directory catalog may describe hundreds of books. Check their grants
        # against the same ready snapshot that supplied their IDs.
        _validate_operations(operations)
        while True:
            catalog, offered = await self._grants_catalog(("host", "project", "notebook"))
            projects = _projects(catalog)
            for project_id, project in projects.items():
                root = project.get("root")
                if isinstance(root, str) and Path(root).is_absolute():
                    projects[project_id] = {**project, "root": str(Path(root).resolve())}
            files: dict[str, Path] = {}
            for book, path in _catalog_files(catalog, projects):
                if directory:
                    if not path.is_relative_to(served) or not path.resolve().is_relative_to(served):
                        continue
                elif path != served and (
                    not path.is_relative_to(served.parent) or path.resolve() != served
                ):
                    continue
                self._check_grants(self._capabilities(offered, book), operations)
                files[book["id"]] = path
            if directory:
                if any(
                    project.get("status") in {"indexed", "partial"}
                    and project.get("root") is not None
                    and Path(project["root"]) == served
                    for project in projects.values()
                ):
                    return files
            elif files:
                return files
            await anyio.sleep(0.05)

    async def emit(
        self, notebook_id: str, event_type: str, data: object, *, key: str | None = None
    ) -> None:
        """Publish a namespaced custom event when this notebook permits notebook.emit."""

        capabilities = await self.capabilities(notebook_id)
        if "notebook.emit" not in capabilities.offered:
            raise HostError("unsupported-operation", "The host does not support notebook.emit.")
        if "notebook.emit" not in capabilities.permitted:
            raise HostError("forbidden", "This notebook does not permit notebook.emit.")
        async with self.response(
            "POST",
            f"notebooks/{segment(notebook_id)}/emit",
            body={"type": event_type, "data": data},
            key=key or self.new_key(),
        ) as reply:
            if reply.status_code != 204:
                raise HostError(
                    "invalid-response", "The host did not acknowledge the custom event."
                )

    async def operations(self, notebook_id: str | None = None) -> frozenset[str]:
        kind = "host" if notebook_id is None else "notebook"
        return _operations(_record(await self.snapshot(kinds=(kind,)), kind, notebook_id))

    async def _grants_catalog(
        self, kinds: Collection[str]
    ) -> tuple[tuple[HostEvent, ...], frozenset[str]]:
        try:
            catalog = await self.snapshot(kinds=kinds)
            return catalog, _operations(_record(catalog, "host"))
        except HostError as error:
            if error.code != "invalid-response" and error.status not in {404, 405}:
                raise
            raise HostError(
                "unsupported-protocol",
                f"The host did not serve a v1 catalog.{self._tested}",
                status=error.status,
            ) from error

    async def capabilities(self, notebook_id: str) -> HostCapabilities:
        catalog, offered = await self._grants_catalog(("host", "notebook"))
        book = _record(catalog, "notebook", notebook_id)
        return self._capabilities(offered, book)

    @staticmethod
    def _capabilities(offered: frozenset[str], book: dict[str, Any]) -> HostCapabilities:
        return HostCapabilities(offered, offered.intersection(_operations(book)))

    async def require(self, notebook_id: str, operations: Collection[str]) -> None:
        """Check that the host offers and the notebook permits every requested operation."""

        _validate_operations(operations)
        capabilities = await self.capabilities(notebook_id)
        self._check_grants(capabilities, operations)

    def _check_grants(self, capabilities: HostCapabilities, operations: Collection[str]) -> None:
        unavailable = set(operations) - capabilities.permitted
        if unavailable:
            denied = unavailable & capabilities.offered
            missing = unavailable - denied
            messages = []
            if missing:
                messages.append(f"Missing operations: {', '.join(sorted(missing))}.")
            if denied:
                messages.append(f"Forbidden operations: {', '.join(sorted(denied))}.")
            raise HostError(
                "forbidden" if denied else "unsupported-operation",
                " ".join(messages) + self._tested,
            )

    async def start(
        self,
        notebook_id: str,
        *,
        key: str | None = None,
        decisions: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        path = f"notebooks/{segment(notebook_id)}/runtime"
        result = await self.request(
            "PUT",
            path,
            key=key or self.new_key(),
            body={"decisions": decisions} if decisions else {},
        )
        if result["state"]["status"] == "ready":
            return result
        return await self._follow(notebook_id, "runtime", result["id"], "ready")

    async def stop(self, notebook_id: str, *, key: str | None = None) -> dict[str, Any]:
        return await self.request(
            "DELETE", f"notebooks/{segment(notebook_id)}/runtime", key=key or self.new_key()
        )

    async def restart(self, notebook_id: str, *, key: str | None = None) -> dict[str, Any]:
        """Restart the notebook's runtime and return the host's runtime record."""
        return await self.request(
            "POST",
            f"notebooks/{segment(notebook_id)}/runtime/restart",
            key=key or self.new_key(),
        )

    async def interrupt(self, notebook_id: str, *, key: str | None = None) -> dict[str, Any]:
        """Interrupt the notebook's running cells and return the host's runtime record."""
        return await self.request(
            "POST",
            f"notebooks/{segment(notebook_id)}/runtime/interrupt",
            key=key or self.new_key(),
        )

    async def save(
        self,
        notebook_id: str,
        *,
        etag: str | None = None,
        decisions: Mapping[str, Any] | None = None,
        key: str | None = None,
    ) -> dict[str, Any]:
        """Write the notebook to the host's store, when its document still has `etag`."""
        return await self.request(
            "POST",
            f"notebooks/{segment(notebook_id)}/save",
            body={"decisions": dict(decisions)} if decisions else {},
            headers=None if etag is None else {"If-Match": f'"{etag}"'},
            key=key or self.new_key(),
        )

    async def reply_input(
        self, notebook_id: str, input_id: str, value: str, *, key: str | None = None
    ) -> dict[str, Any]:
        """Answer a pending `input()` request and return the host's input record."""
        if not isinstance(value, str):
            raise TypeError("An input reply must be a string.")
        return await self.request(
            "POST",
            f"notebooks/{segment(notebook_id)}/runtime/inputs/{segment(input_id)}/reply",
            body={"value": value},
            key=key or self.new_key(),
        )

    async def run(
        self, notebook_id: str, cells: Sequence[Mapping[str, Any]], *, key: str | None = None
    ) -> dict[str, Any]:
        return await self._submit(
            notebook_id,
            f"notebooks/{segment(notebook_id)}/runtime/runs",
            {"cells": list(cells)},
            key or self.new_key(),
        )

    async def execute(
        self, notebook_id: str, code: str, *, key: str | None = None
    ) -> dict[str, Any]:
        return await self._submit(
            notebook_id,
            f"notebooks/{segment(notebook_id)}/runtime/execute",
            {"code": code},
            key or self.new_key(),
        )

    async def cancel(
        self, notebook_id: str, run_id: str, *, key: str | None = None
    ) -> dict[str, Any]:
        try:
            cancelled = await self.request(
                "DELETE",
                f"notebooks/{segment(notebook_id)}/runtime/runs/{segment(run_id)}",
                key=key or self.new_key(),
            )
        except HostError as error:
            # 404 and 409 report a run the host no longer runs.
            if error.status in {404, 409}:
                self._ended(run_id)
            raise
        self._ended(run_id)
        return cancelled

    async def edit(
        self, notebook_id: str, changes: Sequence[Mapping[str, Any]], *, key: str | None = None
    ) -> dict[str, Any]:
        return await self.request(
            "POST",
            f"notebooks/{segment(notebook_id)}/edits",
            body={"changes": list(changes)},
            key=key or self.new_key(),
        )

    async def _follow(
        self, notebook_id: str, kind: str, item_id: str, status: str
    ) -> dict[str, Any]:
        try:
            with anyio.fail_after(self.timeout):
                async with self.events(
                    notebook_id, kinds=(kind,), run_id=item_id if kind == "run" else None
                ) as stream:
                    seen = False
                    async for event in stream:
                        if event.kind == "reset" or (event.kind == "ready" and not seen):
                            raise HostError("stale", f"The host no longer retains the {kind}.")
                        if event.kind == f"{kind}.removed" and event.data.get("id") == item_id:
                            raise HostError("stale", f"The host removed the {kind}.")
                        if event.kind != kind:
                            continue
                        row = _object(event.data.get(kind))
                        if row.get("id") != item_id:
                            continue
                        seen = True
                        state = _object(row.get("state"))
                        if state.get("status") == status:
                            if kind == "run":
                                self._ended(item_id)
                            return row
                        if kind == "runtime" and state.get("status") == "ended":
                            raise HostError(
                                "no-runtime", "The notebook runtime ended during startup."
                            )
        except TimeoutError as error:
            raise HostError("timeout", f"Timed out waiting for the {kind}.") from error
        raise HostError(
            "connection-failed", f"The host stream closed while waiting for the {kind}."
        )

    async def follow_run(self, notebook_id: str, run_id: str) -> dict[str, Any]:
        return await self._follow(notebook_id, "run", run_id, "completed")

    async def run_cells(
        self,
        notebook_id: str,
        *,
        submitted: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Run every cell from one document snapshot and wait for its correlated outcome.

        `submitted` receives the host's acceptance of the run before the wait.
        """

        document = await self.snapshot(notebook_id, kinds=("document", "cell"))
        cells = {
            frame.data["cell"]["id"]: frame.data["cell"]["etag"]
            for frame in document
            if frame.kind == "cell"
        }
        order = _record(document, "document").get("order")
        if (
            not isinstance(order, list)
            or not all(isinstance(item, str) for item in order)
            or len(order) != len(cells)
            or set(order) != set(cells)
        ):
            raise HostError("invalid-response", "The host returned an incomplete document.")
        selected = [{"id": cell_id, "etag": cells[cell_id]} for cell_id in order]
        key = self.new_key()
        run_id = None
        terminal = False
        try:
            with anyio.fail_after(self.timeout):
                async with self.events(notebook_id, kinds=("run",)) as stream:
                    async for event in stream:
                        if event.kind == "reset":
                            raise HostError("reset", "The host reset its run stream.")
                        if event.kind == "ready" and run_id is None:
                            accepted = await self.run(notebook_id, selected, key=key)
                            run_id = accepted["id"]
                            if submitted is not None:
                                submitted(accepted)
                        elif event.kind == "run" and event.data.get("request_id") == key:
                            run = _object(event.data.get("run"))
                            if (
                                run_id is not None
                                and run.get("id") == run_id
                                and run["state"]["status"] == "completed"
                            ):
                                terminal = True
                                self._ended(run_id)
                                if run["state"]["outcome"]["kind"] != "succeeded":
                                    raise HostError(
                                        "run-failed",
                                        "The notebook cell run failed or was cancelled.",
                                    )
                                return run
                    raise HostError("connection-failed", "The host ended its run stream.")
        except TimeoutError as error:
            raise HostError("timeout", "The notebook cell run timed out.") from error
        finally:
            if run_id is not None and not terminal:
                with anyio.move_on_after(min(2, self.timeout), shield=True), suppress(HostError):
                    await self.cancel(notebook_id, run_id)

    async def notebook_path(self, notebook_id: str) -> Path:
        """Return the file the host serves for a notebook, as its catalog describes it."""
        catalog = await self.snapshot(kinds=("project", "notebook"))
        for book, path in _catalog_files(catalog):
            if book["id"] == notebook_id:
                return path
        raise HostError("not-found", "The notebook has no file in the host catalog.")

    async def _drivers(self, notebook_id: str) -> HostDrivers:
        from ._adapters import resolve_drivers

        return await resolve_drivers(self, notebook_id)

    async def read_file(
        self,
        notebook_id: str,
        path: str,
        *,
        max_bytes: int = DEFAULT_MEDIA_BYTES,
        read_timeout: float | None = None,
    ) -> tuple[str, bytes]:
        """Return the media type and bytes of a file a notebook output references.

        The notebook's resolved `ResourceReader` serves the read.
        """
        from ._adapters import require_driver

        if self._phase == "closed":
            raise closed()
        reader = (await self._drivers(notebook_id)).resources
        require_driver(reader, "read notebook files")
        assert reader is not None
        return await reader.read_file(
            notebook_id, path, max_bytes=max_bytes, read_timeout=read_timeout
        )

    async def read_value(
        self,
        notebook_id: str,
        variable_id: str,
        *,
        variable_name: str | None = None,
        revision: Revision | None = None,
        pointer: str = "",
        transform: Transform | None = None,
        accept: Sequence[str] = (),
        size: Size | None = None,
        rules: Sequence[Rules] = (),
        max_bytes: int = DEFAULT_MEDIA_BYTES,
    ) -> ValueRead:
        """Read a variable through the notebook's resolved `ValueReader`."""
        from ._adapters import require_driver

        reader = (await self._drivers(notebook_id)).values
        require_driver(reader, "read notebook values")
        assert reader is not None
        try:
            with anyio.fail_after(self.timeout):
                return await reader.read(
                    notebook_id,
                    variable_id,
                    variable_name=variable_name,
                    revision=revision,
                    pointer=pointer,
                    transform=transform,
                    accept=accept,
                    size=size,
                    rules=rules,
                    max_bytes=byte_limit(max_bytes),
                )
        except TimeoutError as error:
            raise HostError("timeout", "The host value read timed out.") from error

    async def read_media(
        self, notebook_id: str, handle: MediaHandle, *, max_bytes: int = DEFAULT_MEDIA_BYTES
    ) -> bytes:
        """Read a media handle's bytes through the notebook's resolved `ValueReader`."""
        from ._adapters import require_driver

        reader = (await self._drivers(notebook_id)).values
        require_driver(reader, "read notebook values")
        assert reader is not None
        try:
            with anyio.fail_after(self.timeout):
                return await reader.read_media(notebook_id, handle, max_bytes=byte_limit(max_bytes))
        except TimeoutError as error:
            raise HostError("timeout", "The host media read timed out.") from error


async def connect_host(
    url: str,
    token: str,
    *,
    access_token: str | None = None,
    timeout: float = 30.0,
    key_factory: Callable[[], str] | None = None,
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
    allow_insecure_http: bool = False,
) -> HostClient:
    """Connect to a running host by its API URL and check that it serves the v1 catalog.

    The URL follows the `HostClient` address policy. The caller closes the
    returned client. Raises `unsupported-protocol` when the server does not
    speak Host Protocol v1.
    """
    client = HostClient(
        url,
        token,
        access_token=access_token,
        timeout=timeout,
        key_factory=key_factory,
        adapters=adapters,
        drivers=drivers,
        allow_insecure_http=allow_insecure_http,
    )
    try:
        await client._grants_catalog(("host",))
    except BaseException:
        with anyio.CancelScope(shield=True):
            await client.aclose()
        raise
    return client


async def read_root(
    client: HostClient,
    path: str,
    *,
    headers: Mapping[str, str],
    expected: int | None,
    max_bytes: int,
    read_timeout: float | None,
) -> tuple[str, bytes]:
    """Read a file from the host origin. The caller supplies its credential header."""
    if client._phase == "closed":
        raise closed()
    if client._root is None:
        raise HostError(
            "unsupported-operation",
            f"This host serves no notebook file at {path!r}. marimo serves notebook files "
            f"from the origin of an API URL that ends in {_API}.",
            status=501,
        )
    request = client._connection.client.build_request(
        "GET",
        client._root + "/" + quote(path, safe="@/"),
        headers=headers,
        timeout=client.timeout if read_timeout is None else read_timeout,
    )
    try:
        with anyio.fail_after(client.timeout if read_timeout is None else None):
            async with client._connection.stream(request) as reply:
                if reply.status_code != 200:
                    code = {401: "unauthorized", 403: "forbidden", 404: "not-found"}.get(
                        reply.status_code, "host-error"
                    )
                    raise HostError(
                        code,
                        f"Notebook file {path!r} returned HTTP {reply.status_code}.",
                        status=reply.status_code,
                    )
                try:
                    data = await _bytes(reply, max_bytes if expected is None else expected)
                except HostError as error:
                    if expected is None or error.code != "too-large":
                        raise
                    raise HostError(
                        "invalid-response", "A virtual file changed byte length."
                    ) from error
                if expected is not None and len(data) != expected:
                    raise HostError("invalid-response", "A virtual file changed byte length.")
                mime = reply.headers.get("Content-Type") or "application/octet-stream"
                return mime, data
    except (TimeoutError, httpx.TimeoutException) as error:
        raise HostError("timeout", "The notebook file read timed out.") from error
    except httpx.HTTPError as error:
        raise HostError("connection-failed", "The notebook file connection failed.") from error
