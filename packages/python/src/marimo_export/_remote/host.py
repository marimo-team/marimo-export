"""Client for marimo host v1 catalog, runtime, and correlated execution streams."""

from __future__ import annotations

import http.client
import json
import math
import os.path
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import cast
from urllib.parse import quote, urlsplit
from uuid import uuid4

from marimo_export._diagnostics import safe_diagnostic
from marimo_export._json import JsonObject, JsonValue, decode_json_object
from marimo_export._remote.auth import _loopback, parse_server_address
from marimo_export._remote.sse import SSEError, SSEParser
from marimo_export.errors import ExecutionError, TransportError

_CHUNK = 64 * 1024
_EVENT_LIMIT = 40 * 1024 * 1024
_CATALOG_LIMIT = 1024 * 1024
_STDOUT_LIMIT = 9 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class HostNotebook:
    id: str
    name: str
    path: str | None
    operations: frozenset[str]
    runtime_id: str | None


def _object(value: JsonValue) -> JsonObject:
    if not isinstance(value, dict):
        raise TransportError("The marimo host returned an invalid record.")
    return value


def _text(value: JsonValue) -> str:
    if not isinstance(value, str) or not value:
        raise TransportError("The marimo host returned an invalid record field.")
    return value


def _strings(value: JsonValue) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise TransportError("The marimo host returned an invalid list of names.")
    return cast(list[str], value)


def _segment(value: str) -> str:
    if not value or value in {".", ".."} or "/" in value or "\\" in value:
        raise ValueError("A host resource id must identify a single URL segment.")
    return quote(value, safe="")


def _record(payload: bytes | str) -> JsonObject:
    try:
        return decode_json_object(payload, "marimo host record")
    except (ValueError, TypeError, RecursionError):
        raise TransportError("The marimo host returned invalid JSON.") from None


class _Deadline:
    def __init__(self, timeout: float) -> None:
        self.timeout = timeout
        self.renew()

    def renew(self) -> None:
        self.expires = time.monotonic() + self.timeout

    def remaining(self) -> float:
        seconds = self.expires - time.monotonic()
        if seconds <= 0:
            raise TransportError("The marimo host operation timed out.", code="host_timeout")
        return seconds


class HostClient:
    """Read host snapshots and issue notebook-scoped runtime operations."""

    def __init__(self, api_url: str, *, token: str, timeout: float) -> None:
        if not token:
            raise ValueError("A host bearer token is required.")
        address = parse_server_address(api_url, access_token=token)
        self._url = urlsplit(address.base_url)
        if self._url.hostname is None or not _loopback(self._url.hostname):
            raise ValueError("A marimo host v1 URL must use a loopback address.")
        self._token = token
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Host timeout must be positive and finite.")
        self._timeout = timeout

    def redact(self, text: str) -> str:
        return text.replace(self._token, "[redacted]")

    @contextmanager
    def _response(
        self,
        method: str,
        path: str,
        deadline: _Deadline,
        *,
        content_type: str,
        body: JsonObject | None = None,
        key: str | None = None,
    ) -> Iterator[Iterator[bytes]]:
        hostname = self._url.hostname
        assert hostname is not None
        factory = (
            http.client.HTTPSConnection
            if self._url.scheme == "https"
            else http.client.HTTPConnection
        )
        conn = factory(hostname, self._url.port, timeout=deadline.remaining())
        headers = {"Authorization": f"Bearer {self._token}", "Accept": content_type}
        if key is not None:
            headers["Idempotency-Key"] = key
        data = None
        if body is not None:
            data = json.dumps(
                body, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode()
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, self._url.path + path, data, headers=headers)
            sock = conn.sock
            assert sock is not None
            sock.settimeout(deadline.remaining())
            with conn.getresponse() as response:
                if not 200 <= response.status < 300:
                    raise TransportError(
                        f"The marimo host returned HTTP {response.status}.",
                        details={"status": response.status},
                    )
                if response.headers.get_content_type() != content_type:
                    raise TransportError("The marimo host returned an unexpected content type.")

                def chunks() -> Iterator[bytes]:
                    while True:
                        sock.settimeout(deadline.remaining())
                        chunk = response.read1(_CHUNK)
                        deadline.remaining()
                        if not chunk:
                            return
                        yield chunk

                yield chunks()
        except TimeoutError as error:
            raise TransportError(
                "The marimo host operation timed out.", code="host_timeout"
            ) from error
        except (OSError, http.client.HTTPException) as error:
            raise TransportError("The marimo host connection failed.") from error
        finally:
            conn.close()

    def _mutate(
        self,
        method: str,
        path: str,
        deadline: _Deadline,
        *,
        body: JsonObject | None = None,
        key: str | None = None,
    ) -> JsonObject:
        with self._response(
            method,
            path,
            deadline,
            body=body,
            key=key or uuid4().hex,
            content_type="application/json",
        ) as chunks:
            payload = bytearray()
            for chunk in chunks:
                if len(payload) + len(chunk) > _EVENT_LIMIT:
                    raise TransportError("The marimo host response exceeded its size limit.")
                payload.extend(chunk)
            return _record(bytes(payload))

    @contextmanager
    def _events(
        self, path: str, kinds: str, deadline: _Deadline
    ) -> Iterator[Iterator[tuple[str, JsonObject]]]:
        with self._response(
            "GET", f"{path}events?kinds={kinds}", deadline, content_type="text/event-stream"
        ) as chunks:

            def events() -> Iterator[tuple[str, JsonObject]]:
                parser = SSEParser(_EVENT_LIMIT)
                for chunk in chunks:
                    deadline.remaining()
                    for event in parser.feed(chunk):
                        if event.event == "reset":
                            raise TransportError("The marimo host reset its event stream.")
                        yield event.event, _record(event.data)
                raise TransportError("The marimo host closed its event stream.")

            try:
                yield events()
            except SSEError as error:
                raise TransportError(str(error)) from error

    def notebooks(self) -> tuple[HostNotebook, ...]:
        roots: dict[str, str | None] = {}
        notebooks: list[JsonObject] = []
        ready: dict[str, str] = {}
        size = 0
        with self._events("", "project,notebook,runtime", _Deadline(self._timeout)) as events:
            for kind, event in events:
                if kind == "ready":
                    break
                if kind not in {"project", "notebook", "runtime"}:
                    continue
                row = _object(event.get(kind))
                size += len(json.dumps(row, ensure_ascii=True))
                if size > _CATALOG_LIMIT:
                    raise TransportError("The marimo host catalog exceeded its size limit.")
                if kind == "project":
                    root = row.get("root")
                    roots[_text(row.get("id"))] = None if root is None else _text(root)
                elif kind == "runtime":
                    if _object(row.get("state")).get("status") == "ready":
                        ready[_text(row.get("notebook_id"))] = _text(row.get("id"))
                else:
                    notebooks.append(row)
        result: list[HostNotebook] = []
        for row in notebooks:
            root = roots.get(_text(row.get("project_id")))
            path = row.get("path")
            result.append(
                HostNotebook(
                    _text(row.get("id")),
                    _text(row.get("name")),
                    os.path.join(root, _text(path))
                    if root is not None and path is not None
                    else None,
                    frozenset(_strings(row.get("operations"))),
                    ready.get(_text(row.get("id"))),
                )
            )
        return tuple(result)

    def start(self, notebook_id: str) -> None:
        path = f"notebooks/{_segment(notebook_id)}/"
        deadline = _Deadline(self._timeout)
        with self._events(path, "runtime", deadline) as events:
            _runtime_snapshot(events)
            runtime = self._mutate("PUT", path + "runtime", deadline, body={})
            runtime_id = _text(runtime.get("id"))
            if _object(runtime.get("state")).get("status") == "ready":
                return
            for kind, event in events:
                if kind == "runtime":
                    runtime = _object(event.get(kind))
                    if runtime.get("id") == runtime_id:
                        status = _object(runtime.get("state")).get("status")
                        if status == "ready":
                            return
                        if status == "ended":
                            raise TransportError("The marimo runtime ended during startup.")

    def stop(self, notebook_id: str, *, timeout: float | None = None) -> None:
        self._mutate(
            "DELETE",
            f"notebooks/{_segment(notebook_id)}/runtime",
            _Deadline(self._timeout if timeout is None else timeout),
        )

    def run_cells(self, notebook_id: str) -> None:
        path = f"notebooks/{_segment(notebook_id)}/"
        deadline = _Deadline(self._timeout)
        cells: dict[str, str] = {}
        order: list[str] | None = None
        with self._events(path, "cell,document,run,execution,console,output", deadline) as events:
            for kind, event in events:
                if kind == "ready":
                    break
                if kind == "cell":
                    cell = _object(event.get(kind))
                    cells[_text(cell.get("id"))] = _text(cell.get("etag"))
                if kind == "document":
                    order = _strings(_object(event.get(kind)).get("order"))
            if order is None or set(cells) != set(order) or len(cells) != len(order):
                raise TransportError("The marimo host returned an incomplete document.")
            selected: list[JsonValue] = [{"id": cell, "etag": cells[cell]} for cell in order]
            self._run(path, "runs", {"cells": selected}, events, deadline)

    def execute(self, notebook_id: str, code: str, *, runtime_id: str | None = None) -> str:
        path = f"notebooks/{_segment(notebook_id)}/"
        deadline = _Deadline(self._timeout)
        with self._events(path, "runtime,run,execution,console,output", deadline) as events:
            current = _runtime_snapshot(events)
            if runtime_id is not None and current != runtime_id:
                raise TransportError("The selected marimo runtime changed.", code="runtime_changed")
            return self._run(
                path, "execute", {"code": code}, events, deadline, runtime_id=runtime_id
            )

    def _run(
        self,
        path: str,
        operation: str,
        body: JsonObject,
        events: Iterator[tuple[str, JsonObject]],
        deadline: _Deadline,
        *,
        runtime_id: str | None = None,
    ) -> str:
        key = uuid4().hex
        run = self._mutate(
            "POST", path + "runtime/" + operation, _Deadline(self._timeout), body=body, key=key
        )
        deadline.renew()
        run_id = _text(run.get("id"))
        terminal = False
        executions: set[str] = set()
        scratch_id: str | None = None
        failure: ExecutionError | None = None
        stdout: dict[str, tuple[int, str]] = {}
        size = 0
        try:
            if runtime_id is not None and run.get("runtime_id") != runtime_id:
                raise TransportError("The selected marimo runtime changed.", code="runtime_changed")
            for kind, event in events:
                if event.get("request_id") != key:
                    continue
                if kind == "run":
                    run = _object(event.get(kind))
                    if run.get("id") != run_id:
                        continue
                    deadline.renew()
                    state = _object(run.get("state"))
                    if state.get("status") == "completed":
                        terminal = True
                        outcome = _object(state.get("outcome")).get("kind")
                        if outcome == "succeeded":
                            return "".join(text for _, text in sorted(stdout.values()))
                        if operation == "runs":
                            if failure is not None:
                                raise failure
                            raise ExecutionError(
                                "The initial notebook run failed or was cancelled."
                            )
                        raise TransportError(
                            "The marimo host scratch execution failed or was cancelled."
                        )
                elif kind == "execution":
                    execution = _object(event.get(kind))
                    if execution.get("run_id") == run_id:
                        execution_id = _text(execution.get("id"))
                        executions.add(execution_id)
                        deadline.renew()
                        if execution.get("cell_id") is None:
                            scratch_id = execution_id
                        elif operation == "runs" and failure is None:
                            failure = self._cell_failure(execution)
                elif kind in {"console", "output"}:
                    item = _object(event.get(kind))
                    owner = _text(item.get("execution_id"))
                    if owner not in executions:
                        continue
                    deadline.renew()
                    if kind != "console" or owner != scratch_id:
                        continue
                    content = _object(item.get("content"))
                    if content.get("stream") != "stdout":
                        continue
                    text = content.get("text")
                    seq = item.get("seq")
                    if not isinstance(text, str) or type(seq) is not int or seq < 0:
                        raise TransportError("The marimo host returned an invalid console record.")
                    item_id = _text(item.get("id"))
                    size -= len(stdout.get(item_id, (0, ""))[1].encode())
                    size += len(text.encode())
                    if size > _STDOUT_LIMIT or len(stdout) >= 65536:
                        raise TransportError("The marimo host console exceeded its size limit.")
                    stdout[item_id] = (seq, text)
            raise TransportError("The marimo host stream ended before completion.")
        finally:
            if not terminal:
                with suppress(TransportError):
                    self._mutate(
                        "DELETE",
                        path + f"runtime/runs/{_segment(run_id)}",
                        _Deadline(min(2, self._timeout)),
                    )

    def _cell_failure(self, execution: JsonObject) -> ExecutionError | None:
        state = _object(execution.get("state"))
        if state.get("status") != "completed":
            return None
        outcome = _object(state.get("outcome"))
        if outcome.get("kind") != "failed":
            return None
        error = _object(outcome.get("error"))
        cell = safe_diagnostic(_text(execution.get("cell_id")), secrets=(self._token,))
        kind = safe_diagnostic(_text(error.get("kind")), secrets=(self._token,))
        name = safe_diagnostic(_text(error.get("name") or kind), secrets=(self._token,))
        return ExecutionError(
            f"the initial notebook run failed in cell {cell!r} with {name}",
            details={"cell_id": cell, "exception_type": name, "status": kind},
        )


def _runtime_snapshot(events: Iterator[tuple[str, JsonObject]]) -> str | None:
    current = None
    for kind, event in events:
        if kind == "ready":
            return current
        if kind == "runtime":
            runtime = _object(event.get("runtime"))
            if _object(runtime.get("state")).get("status") == "ready":
                current = _text(runtime.get("id"))
    raise TransportError("The marimo host returned an incomplete snapshot.")
