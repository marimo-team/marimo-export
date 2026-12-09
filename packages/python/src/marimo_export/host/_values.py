"""Revision-stamped host value reads and media handles."""

from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import json
import re
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import files
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import anyio
import msgspec

from marimo_export.host._client import DEFAULT_EVENT_BYTES, HostError, segment
from marimo_export.values import (
    MAX_ACCEPTED_MEDIA_TYPES,
    MAX_SELECTOR_BYTES,
    MAX_SELECTOR_STEPS,
    Size,
    _is_text,
    normalize_accept,
)

if TYPE_CHECKING:
    from marimo_export.host._client import HostClient, HostEvent

_READ = "studio.variable.read"
_ARROW = "application/vnd.apache.arrow.stream"
_SLICE = 4 * 1024 * 1024
_EMBED = 1_000_000
_HELD_LIMIT = 128 * 1024 * 1024
_WATCHED = ("runtime", "variable", "run", "execution", "output")


class Revision(msgspec.Struct, frozen=True):
    execution_id: str
    update: int


class ValueMedia(msgspec.Struct, frozen=True):
    mimetype: str
    data: str
    width: int | None = None
    height: int | None = None


class MediaHandle(msgspec.Struct, frozen=True):
    media_id: str
    mimetype: str
    size: int
    width: int | None = None
    height: int | None = None


class ValueRead(msgspec.Struct, frozen=True):
    variable_id: str
    revision: Revision
    content: ValueMedia | MediaHandle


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


def _pointer(text: str) -> tuple[str, ...]:
    if not isinstance(text, str) or len(text.encode()) > MAX_SELECTOR_BYTES:
        raise ValueError("A value pointer must be bounded UTF-8 text.")
    if not text:
        return ()
    if not text.startswith("/") or re.search("~(?![01])", text):
        raise ValueError("A value pointer must be an RFC 6901 JSON Pointer.")
    tokens = tuple(t.replace("~1", "/").replace("~0", "~") for t in text[1:].split("/"))
    if len(tokens) > MAX_SELECTOR_STEPS:
        raise ValueError("The value pointer has too many steps.")
    return tokens


def _accepted(values: Iterable[str]) -> tuple[str, ...]:
    if isinstance(values, str):
        raise TypeError("accept must be an iterable of media types.")
    result = []
    for value in values:
        media = "*/*" if value == "*/*" else normalize_accept((value,))[0]
        if media in result or len(result) == MAX_ACCEPTED_MEDIA_TYPES:
            raise ValueError("The accept list contains a duplicate or exceeds its limit.")
        result.append(media)
    return tuple(result)


def _revision(row: dict[str, Any]) -> Revision:
    try:
        return msgspec.convert(row["revision"], type=Revision)
    except (KeyError, msgspec.ValidationError) as error:
        raise HostError("invalid-response", "The variable has an invalid revision.") from error


def _dimensions(row: dict[str, Any]) -> tuple[int | None, int | None]:
    width, height = row.get("width"), row.get("height")
    for dim in (width, height):
        if dim is not None and (type(dim) is not int or dim < 0):
            raise HostError("invalid-response", "The host returned invalid display dimensions.")
    return width, height


def _mime(row: dict[str, Any]) -> str:
    try:
        return normalize_accept((row["mimetype"],))[0]
    except (KeyError, TypeError, ValueError) as error:
        raise HostError("invalid-response", "The host returned an invalid media type.") from error


def _wire_budget(max_bytes: int) -> int:
    # JSON can use six ASCII bytes for one control character. Handles and
    # revision metadata also need room when the selected value is empty.
    return min(max_bytes * 6 + 65536, 2**53 - 1)


def _media(
    row: dict[str, Any], max_bytes: int, width: int | None = None, height: int | None = None
) -> ValueMedia:
    data = row.get("data")
    if not isinstance(data, str):
        raise HostError("invalid-response", "The host returned invalid media data.")
    mime = _mime(row)
    if _is_text(mime):
        size = len(data.encode())
    else:
        prefix = f"data:{mime};base64,"
        encoded = data[len(prefix) :] if data[: len(prefix)].lower() == prefix else data
        if len(encoded) > ((max_bytes + 2) // 3) * 4:
            raise HostError("too-large", "The host media exceeds the read limit.")
        try:
            size = len(base64.b64decode(encoded, validate=True))
        except (ValueError, binascii.Error):
            raise HostError("invalid-response", "The host returned invalid base64 media.") from None
    if size > max_bytes:
        raise HostError("too-large", "The host media exceeds the read limit.")
    return ValueMedia(mime, data, width, height)


@cache
def _programs() -> tuple[str, str]:
    return (
        files("marimo_export").joinpath("values.py").read_text(encoding="utf-8"),
        files("marimo_export.host").joinpath("_read_program.py").read_text(encoding="utf-8"),
    )


def _code(request: dict[str, Any]) -> str:
    renderer, program = _programs()
    encoded = json.dumps(request, ensure_ascii=True, allow_nan=False)
    return (
        "_export_inputs = globals().copy()\n"
        "_export_render = {'__name__': '__main__'}\n"
        "_export_read = {'__name__': '__main__'}\n"
        f"exec({renderer!r}, _export_render)\n"
        f"exec({program!r}, _export_read)\n"
        f"_export_request = _export_read['json'].loads({encoded!r})\n"
        "_export_read['answer'](_export_inputs, _export_request, _export_render)"
    )


class _Changed(Exception):
    pass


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


class ValueReader:
    def __init__(self, client: HostClient) -> None:
        self._host = client
        self._held: dict[str, _Held] = {}
        self._held_bytes = 0

    def clear(self) -> None:
        self._held.clear()
        self._held_bytes = 0

    async def read(
        self,
        notebook_id: str,
        variable_id: str,
        *,
        pointer: str = "",
        accept: Iterable[str] = (),
        size: Size | None = None,
        max_bytes: int,
    ) -> ValueRead:
        tokens = _pointer(pointer)
        accepted = _accepted(accept)
        if size is not None and not isinstance(size, Size):
            raise TypeError("size must be a Size.")
        caps = await self._host.capabilities(notebook_id)
        if _READ in caps.served:
            if size is not None:
                raise HostError(
                    "unsupported-operation", "The host value route does not accept a drawing size."
                )
            return await self._forward(notebook_id, variable_id, pointer, accepted, max_bytes)
        if _READ not in caps.emulated:
            raise HostError(
                "forbidden" if _READ in caps.offered else "unsupported-operation",
                "Variable reads are unavailable for this notebook.",
            )

        for _ in range(3):
            try:
                return await self._read_slices(
                    notebook_id, variable_id, tokens, accepted, size, max_bytes
                )
            except _Changed:
                continue
        raise HostError("conflict", "The variable changed during every read.")

    async def _forward(
        self, notebook: str, variable: str, pointer: str, accepted: tuple[str, ...], max_bytes: int
    ) -> ValueRead:
        path = f"notebooks/{segment(notebook)}/studio/variables/{segment(variable)}/value"
        params = {}
        if pointer:
            params["pointer"] = pointer
        if accepted:
            params["accept"] = ",".join(accepted)
        row = await self._host.request(
            "GET", path, params=params, max_bytes=_wire_budget(max_bytes)
        )
        if row.get("variable_id") != variable:
            raise HostError("invalid-response", "The host returned another variable.")
        content = row.get("value")
        if not isinstance(content, dict):
            raise HostError("invalid-response", "The host returned an invalid variable value.")
        metadata = content.get("metadata", {})
        if not isinstance(metadata, dict):
            raise HostError("invalid-response", "The host returned invalid media metadata.")
        width, height = _dimensions(metadata)
        value: ValueMedia | MediaHandle
        if content.get("kind") == "media" and isinstance(content.get("media"), dict):
            value = _media(content["media"], max_bytes, width, height)
        elif content.get("kind") == "handle":
            length, handle = content.get("size"), content.get("media_id")
            if type(length) is not int or length < 0 or not isinstance(handle, str) or not handle:
                raise HostError("invalid-response", "The host returned an invalid media handle.")
            if length > max_bytes:
                raise HostError("too-large", "The media handle exceeds the read limit.")
            value = MediaHandle(handle, _mime(content), length, width, height)
        else:
            raise HostError("invalid-response", "The host returned an unknown value kind.")
        if accepted and "*/*" not in accepted and value.mimetype not in accepted:
            raise HostError("invalid-response", "The host returned an unrequested media type.")
        return ValueRead(variable, _revision(row), value)

    async def _answer(
        self,
        notebook: str,
        variable: str,
        request: dict[str, Any],
        expected: Revision | None,
    ) -> tuple[str, Revision, ValueMedia | _Slice]:
        async with self._host.events(
            notebook,
            kinds=_WATCHED,
            max_event_bytes=max(_wire_budget(request["limit"]), DEFAULT_EVENT_BYTES),
        ) as frames:
            row, runtime = await _ready(frames, variable)
            seen = _revision(row)
            if expected is not None and expected != seen:
                raise _Changed
            nonce = uuid4().hex
            code = _code({**request, "nonce": nonce, "name": row["name"]})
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
                        seen = _revision(data["variable"])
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
                        if state["outcome"]["kind"] != "succeeded":
                            raise HostError(
                                "conflict", "The host could not execute the value read."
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
                _media(output, request["limit"])
                if output is not None
                else ValueMedia("text/plain", "")
            )
        if value.get("kind") == "error":
            raise HostError(str(value["code"]), str(value["message"]))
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
        mime = _mime(value)
        if mime not in request["accept"]:
            raise HostError("invalid-response", "The host returned an unrequested media type.")
        data = value.get("data")
        try:
            if not isinstance(data, str) or len(data) > ((_SLICE + 2) // 3) * 4:
                raise ValueError
            chunk = base64.b64decode(data, validate=True)
        except (ValueError, binascii.Error):
            raise HostError("invalid-response", "The slice is not bounded base64.") from None
        if len(chunk) != min(size - start, request["slice"]):
            raise HostError("invalid-response", "The host returned an incomplete slice.")
        return _Slice(mime, size, digest, chunk, *_dimensions(value))

    async def _read_slices(
        self,
        notebook: str,
        variable: str,
        tokens: tuple[str, ...],
        accept: tuple[str, ...],
        size: Size | None,
        max_bytes: int,
    ) -> ValueRead:
        request = {
            "tokens": tokens,
            "accept": accept,
            "limit": max_bytes,
            "slice": _SLICE,
            "start": 0,
            "size": None if size is None else {"width": size.width, "height": size.height},
        }
        runtime, rev, first = await self._answer(notebook, variable, request, None)
        if isinstance(first, ValueMedia):
            return ValueRead(variable, rev, first)
        data = bytearray(first.data)
        while len(data) < first.size:
            request.update(start=len(data), accept=(first.mimetype,))
            part_runtime, _, part = await self._answer(notebook, variable, request, rev)
            if part_runtime != runtime:
                raise _Changed
            if isinstance(part, ValueMedia) or (part.digest, part.size) != (
                first.digest,
                first.size,
            ):
                raise _Changed
            data.extend(part.data)
        if hashlib.sha256(data).hexdigest() != first.digest:
            raise HostError("invalid-response", "The media digest disagrees with its bytes.")
        content: ValueMedia | MediaHandle
        if first.mimetype == _ARROW or len(data) > _EMBED:
            content = MediaHandle(uuid4().hex, first.mimetype, len(data), first.width, first.height)
            for key, held in tuple(self._held.items()):
                if (held.notebook, held.variable) == (notebook, variable) and held.revision != rev:
                    self._held_bytes -= len(self._held.pop(key).data)
            while self._held and (
                self._held_bytes + len(data) > _HELD_LIMIT or len(self._held) >= 1024
            ):
                key = next(iter(self._held))
                self._held_bytes -= len(self._held.pop(key).data)
            self._held[content.media_id] = _Held(
                notebook, variable, rev, runtime, content, bytes(data)
            )
            self._held_bytes += len(data)
        else:
            media_type = first.mimetype
            if _is_text(media_type):
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    raise HostError(
                        "invalid-response", "The host returned invalid UTF-8 media."
                    ) from None
            else:
                text = base64.b64encode(data).decode("ascii")
            content = ValueMedia(media_type, text, first.width, first.height)
        return ValueRead(variable, rev, content)

    async def media(self, notebook: str, handle: MediaHandle, *, max_bytes: int) -> bytes:
        if (
            not isinstance(handle, MediaHandle)
            or type(handle.size) is not int
            or not 0 <= handle.size <= 2**53 - 1
        ):
            raise ValueError("The media handle must declare a bounded byte length.")
        if handle.size > max_bytes:
            raise HostError("too-large", "The media handle exceeds the read limit.")
        caps = await self._host.capabilities(notebook)
        held = self._held.get(handle.media_id)
        if held is not None and held.notebook == notebook and held.handle == handle:
            if _READ not in caps.emulated:
                raise HostError("forbidden", "The client cannot read the stored variable.")
            async with self._host.events(notebook, kinds=("variable", "runtime")) as frames:
                current, runtime = await _ready(frames, held.variable)
            if runtime != held.runtime_id or _revision(current) != held.revision:
                raise HostError("not-found", "The media handle's revision has expired.")
            return held.data
        if _READ not in caps.served:
            raise HostError("not-found", "The notebook has no such media handle.")
        path = f"notebooks/{segment(notebook)}/studio/media/{segment(handle.media_id)}"
        async with self._host.response("GET", path) as response:
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if mime != handle.mimetype:
                raise HostError("invalid-response", "The media type disagrees with the handle.")
            data = bytearray()
            async for part in response.aiter_bytes():
                if len(data) + len(part) > handle.size:
                    raise HostError("invalid-response", "The media exceeds its declared size.")
                data.extend(part)
        if len(data) != handle.size:
            raise HostError("invalid-response", "The media ended before its declared size.")
        return bytes(data)
