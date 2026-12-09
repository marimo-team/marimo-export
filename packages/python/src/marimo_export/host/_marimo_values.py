"""Read revision-stamped notebook values through marimo's Python scratch execution."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import re
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import anyio

from marimo_export.values import (
    ReadSpec,
    Rules,
    Size,
    Transform,
    _compile_source,
    _SourceError,
    is_text,
    normalize_accept,
)

from ._adapters import check_reads
from ._client import DEFAULT_EVENT_BYTES, DEFAULT_MEDIA_BYTES, HostError, byte_limit
from ._connection import closed
from ._values import (
    MediaHandle,
    Revision,
    ValueMedia,
    ValueRead,
    inline_media,
    media_dimensions,
    media_type,
    pointer_tokens,
    variable_revision,
    wire_budget,
)
from .program import build_read_code

if TYPE_CHECKING:
    from ._client import HostClient, HostEvent

_ARROW = "application/vnd.apache.arrow.stream"
_SLICE = 4 * 1024 * 1024
_EMBED = 1_000_000
_HELD_LIMIT = 128 * 1024 * 1024
_WATCHED = ("runtime", "variable", "run", "execution", "output")


@dataclass(frozen=True, slots=True)
class _Held:
    notebook: str
    variable: str
    revision: Revision
    runtime_id: str
    handle: MediaHandle
    data: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class _Slice:
    mimetype: str
    size: int
    digest: str
    data: bytes
    width: int | None
    height: int | None


class _Changed(Exception):
    pass


# The read problems this reader answers, by code. The recording
# specification's read problem table decides which of them a recorder keeps.
_PROBLEMS = {
    "invalid-request": (400, "Invalid request"),
    "not-found": (404, "Not found"),
    "not-acceptable": (406, "Not acceptable"),
    "nondeterministic": (409, "Nondeterministic"),
    "too-large": (413, "Content too large"),
    "read-failed": (500, "Read failed"),
}


def _problem_error(code: str, message: str, **fields: Any) -> HostError:
    status, title = _PROBLEMS[code]
    problem = {
        "type": f"urn:marimo:problem:{code}",
        "title": title,
        "status": status,
        "detail": message,
        **fields,
    }
    return HostError(code, message, problem=problem)


@dataclass(frozen=True, slots=True)
class _Program:
    transform: Transform | None
    rules: tuple[Rules, ...]


async def _ready(frames: AsyncIterator[HostEvent], variable_id: str) -> tuple[dict[str, Any], str]:
    row = None
    runtime = None
    async for frame in frames:
        if frame.kind == "reset":
            raise HostError("conflict", "The host reset the value read.")
        if frame.kind == "runtime":
            record = frame.data["runtime"]
            if record["state"]["status"] == "ready":
                runtime = record["id"]
        if frame.kind == "variable" and frame.data["variable"]["id"] == variable_id:
            row = frame.data["variable"]
        if frame.kind == "ready":
            if row is None:
                raise HostError("not-found", "The host has no such variable.")
            if runtime is None:
                raise HostError("no-runtime", "The value requires a running notebook.")
            return row, runtime
    raise HostError("invalid-response", "The stream ended before the snapshot was ready.")


class _HeldMedia:
    """Large values a client read in slices, served again by their media handles."""

    def __init__(self) -> None:
        self.items: dict[str, _Held] = {}
        self.size = 0
        self.closed = False

    def close(self) -> None:
        self.closed = True
        self.items.clear()
        self.size = 0


class PythonScratchValueReader:
    """Read a variable through `runtime.execute` scratch code that renders it in slices.

    Media larger than the inline budget stays in the client's memory and
    returns as a handle. A handle reads its bytes only while the variable
    keeps the revision and runtime it was read from.
    """

    def __init__(self, client: HostClient) -> None:
        self._host = client
        self._store = client.shared(_HeldMedia, _HeldMedia)

    def check(self, reads: Mapping[str, ReadSpec], rules: Sequence[Rules]) -> None:
        """Serve Python transforms and rules, pointers, and sizes.

        Every transform and rules source must compile. A source that does not
        raises an `invalid-request` problem naming its file and line.
        """
        check_reads(reads, rules, languages=("python",), features=("pointer", "size"))
        sources = [read.transform for read in reads.values() if read.transform is not None]
        for source in (*sources, *rules):
            try:
                _compile_source(source)
            except _SourceError as error:
                raise _problem_error("invalid-request", str(error)) from None

    async def read(
        self,
        notebook_id: str,
        variable_id: str,
        *,
        variable_name: str | None = None,
        revision: Revision | None = None,
        pointer: str = "",
        transform: Transform | None = None,
        accept: Iterable[str] = (),
        size: Size | None = None,
        rules: Sequence[Rules] = (),
        max_bytes: int = DEFAULT_MEDIA_BYTES,
    ) -> ValueRead:
        tokens = pointer_tokens(pointer)
        accepted = normalize_accept(accept)
        if size is not None and not isinstance(size, Size):
            raise TypeError("size must be a Size.")
        if transform is not None and not isinstance(transform, Transform):
            raise TypeError("transform must be a Transform.")
        program = _Program(transform, tuple(rules))
        if any(not isinstance(source, Rules) for source in program.rules):
            raise TypeError("rules must be Rules.")
        for source in (transform, *program.rules):
            if source is not None and source.language != "python":
                raise HostError(
                    "unsupported-operation",
                    f"The scratch value reader runs Python, not {source.language}.",
                )
        byte_limit(max_bytes)
        for _ in range(3):
            try:
                return await self._read_slices(
                    notebook_id,
                    variable_id,
                    variable_name,
                    tokens,
                    accepted,
                    size,
                    max_bytes,
                    revision,
                    program,
                )
            except _Changed:
                if revision is not None:
                    break
                continue
        raise HostError("conflict", "The variable changed during every read.")

    async def _answer(
        self,
        notebook: str,
        variable: str,
        request: dict[str, Any],
        expected: Revision | None,
        program: _Program,
    ) -> tuple[str, Revision, ValueMedia | _Slice]:
        async with self._host.events(
            notebook,
            kinds=_WATCHED,
            max_event_bytes=max(wire_budget(request["limit"]), DEFAULT_EVENT_BYTES),
        ) as frames:
            row, runtime = await _ready(frames, variable)
            seen = variable_revision(row)
            if expected is not None and expected != seen:
                raise _Changed
            nonce = uuid4().hex
            code = build_read_code(
                {**request, "nonce": nonce, "name": row["name"]},
                program.transform,
                program.rules,
            )
            key = self._host.new_key()
            run = await self._host.execute(notebook, code, key=key)
            run_id = run["id"]
            completed = False
            try:
                if run["runtime_id"] != runtime:
                    raise _Changed
                revision = None
                output = None
                scratch = None
                async for frame in frames:
                    data, kind = frame.data, frame.kind
                    if kind == "reset":
                        raise HostError("conflict", "The host reset the value read.")
                    if kind == "variable" and data["variable"]["id"] == variable:
                        seen = variable_revision(data["variable"])
                    if kind == "variable.removed" and data["id"] == variable:
                        raise HostError("not-found", "The variable was removed during the read.")
                    if kind == "runtime.removed" and data["id"] == runtime:
                        raise _Changed
                    if data.get("request_id") != key:
                        continue
                    if kind == "execution":
                        execution = data["execution"]
                        if execution["run_id"] == run_id and execution["cell_id"] is None:
                            scratch = execution["id"]
                    if kind == "output" and data["output"]["execution_id"] == scratch:
                        output = data["output"]["media"]
                    if kind != "run" or data["run"]["id"] != run_id:
                        continue
                    state = data["run"]["state"]
                    if state["status"] == "queued":
                        continue
                    if revision is None:
                        revision = seen
                        if expected is not None and revision != expected:
                            raise _Changed
                    if state["status"] == "completed":
                        completed = True
                        self._host._ended(run_id)
                        if state["outcome"]["kind"] != "succeeded":
                            raise _problem_error(
                                "read-failed", "The host could not execute the value read."
                            )
                        if scratch is None:
                            raise HostError(
                                "invalid-response", "The run returned no scratch execution."
                            )
                        return runtime, revision, self._decode(output, nonce, request)
                raise HostError("invalid-response", "The host ended the run stream.")
            finally:
                if not completed:
                    with anyio.move_on_after(3, shield=True):
                        with contextlib.suppress(HostError):
                            await self._host.cancel(notebook, run_id)

    @staticmethod
    def _decode(
        output: dict[str, Any] | None, nonce: str, request: dict[str, Any]
    ) -> ValueMedia | _Slice:
        value: Any = None
        if output is not None and output.get("mimetype") == "application/json":
            with contextlib.suppress(ValueError, TypeError):
                value = json.loads(output["data"])
        if not isinstance(value, dict) or value.get("read") != nonce:
            if request["accept"] and "*/*" not in request["accept"]:
                raise HostError(
                    "invalid-response", "The host replaced the requested representation."
                )
            return (
                inline_media(output, request["limit"])
                if output is not None
                else ValueMedia("text/plain", "")
            )
        if value.get("kind") == "error":
            code, message = value.get("code"), value.get("message")
            if code not in _PROBLEMS or not isinstance(message, str):
                raise HostError("invalid-response", "The read program returned an invalid error.")
            fields: dict[str, Any] = {}
            if "path" in value:
                fields = {
                    "path": value["path"],
                    "value_type": value.get("value_type"),
                    "accept": list(request["accept"]),
                    "available": value.get("available", []),
                    "fix": value.get("fix"),
                }
            raise _problem_error(code, message, **fields)
        size, digest, start = value.get("size"), value.get("sha256"), value.get("start")
        if (
            value.get("kind") != "bytes"
            or type(size) is not int
            or not 0 <= size <= request["limit"]
            or type(start) is not int
            or start != request["start"]
            or not isinstance(digest, str)
            or re.fullmatch("[0-9a-f]{64}", digest) is None
        ):
            raise HostError("invalid-response", "The host returned an invalid slice.")
        mime = media_type(value)
        if mime not in request["accept"]:
            raise HostError("invalid-response", "The host returned an unrequested media type.")
        data = value.get("data")
        try:
            if not isinstance(data, str) or len(data) > ((_SLICE + 2) // 3) * 4:
                raise ValueError
            chunk = base64.b64decode(data, validate=True)
        except ValueError:
            raise HostError("invalid-response", "The slice is not bounded base64.") from None
        if len(chunk) != min(size - start, request["slice"]):
            raise HostError("invalid-response", "The host returned an incomplete slice.")
        return _Slice(mime, size, digest, chunk, *media_dimensions(value))

    async def _read_slices(
        self,
        notebook: str,
        variable: str,
        name: str | None,
        tokens: tuple[str, ...],
        accept: tuple[str, ...],
        size: Size | None,
        max_bytes: int,
        expected: Revision | None,
        program: _Program,
    ) -> ValueRead:
        request = {
            "tokens": tokens,
            "accept": accept,
            "limit": max_bytes,
            "slice": _SLICE,
            "start": 0,
            "size": None if size is None else {"width": size.width, "height": size.height},
        }
        runtime, rev, first = await self._answer(notebook, variable, request, expected, program)
        if isinstance(first, ValueMedia):
            return ValueRead(variable, rev, first, "*/*")
        data = bytearray(first.data)
        while len(data) < first.size:
            request.update(start=len(data), accept=(first.mimetype,))
            part_runtime, _, part = await self._answer(notebook, variable, request, rev, program)
            if part_runtime != runtime or isinstance(part, ValueMedia):
                raise _Changed
            if (part.digest, part.size) != (first.digest, first.size):
                # The revision held, so the same value produced other bytes.
                source = (
                    "Its transform or rules are nondeterministic"
                    if program.transform is not None or program.rules
                    else "Its representation is nondeterministic"
                )
                raise _problem_error(
                    "nondeterministic",
                    f"Reading {name or 'the variable'} returned different bytes for the same "
                    f"value revision. {source}, or the value changed in place.",
                )
            data.extend(part.data)
        if hashlib.sha256(data).hexdigest() != first.digest:
            raise HostError("invalid-response", "The media digest disagrees with its bytes.")
        content: ValueMedia | MediaHandle
        # Media larger than the held budget returns inline because no handle could serve it.
        if (first.mimetype == _ARROW or len(data) > _EMBED) and len(data) <= _HELD_LIMIT:
            store = self._store
            if store.closed:
                raise closed()
            content = MediaHandle(uuid4().hex, first.mimetype, len(data), first.width, first.height)
            for key, held in tuple(store.items.items()):
                if (held.notebook, held.variable) == (notebook, variable) and held.revision != rev:
                    store.size -= len(store.items.pop(key).data)
            while store.items and (
                store.size + len(data) > _HELD_LIMIT or len(store.items) >= 1024
            ):
                key = next(iter(store.items))
                store.size -= len(store.items.pop(key).data)
            store.items[content.media_id] = _Held(
                notebook, variable, rev, runtime, content, bytes(data)
            )
            store.size += len(data)
        else:
            media_type = first.mimetype
            if is_text(media_type):
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    raise HostError(
                        "invalid-response", "The host returned invalid UTF-8 media."
                    ) from None
            else:
                text = base64.b64encode(data).decode("ascii")
            content = ValueMedia(media_type, text, first.width, first.height)
        return ValueRead(variable, rev, content, first.mimetype)

    async def read_media(
        self, notebook_id: str, handle: MediaHandle, *, max_bytes: int = DEFAULT_MEDIA_BYTES
    ) -> bytes:
        if (
            not isinstance(handle, MediaHandle)
            or type(handle.size) is not int
            or not 0 <= handle.size <= 2**53 - 1
        ):
            raise ValueError("The media handle must declare a bounded byte length.")
        if handle.size > byte_limit(max_bytes):
            raise HostError("too-large", "The media handle exceeds the read limit.")
        held = self._store.items.get(handle.media_id)
        if held is None or held.notebook != notebook_id or held.handle != handle:
            raise HostError("not-found", "The notebook has no such media handle.")
        # A borrowed host can withdraw the grant that produced the held bytes.
        await self._host.require(notebook_id, ("runtime.execute",))
        async with self._host.events(notebook_id, kinds=("variable", "runtime")) as frames:
            current, runtime = await _ready(frames, held.variable)
        if runtime != held.runtime_id or variable_revision(current) != held.revision:
            raise HostError("not-found", "The media handle's revision has expired.")
        return held.data
