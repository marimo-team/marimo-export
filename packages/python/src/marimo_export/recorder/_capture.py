"""Capture one settled notebook state and its referenced files over the host protocol."""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, Protocol

import anyio
import msgspec

from marimo_export._json import JsonObject, canonical_bytes
from marimo_export.host import Control as LiveControl
from marimo_export.host import HostClient, HostError, HostEvent, MediaHandle
from marimo_export.recording import (
    Control,
    Event,
    Extension,
    Media,
    ReadProblem,
    RecordedRead,
    RecordedReadProblem,
    RecordedState,
    RecordingLimits,
    Revision,
    WidgetState,
)
from marimo_export.values import Size, normalize_accept

from ._files import data_files, media_files, text_media

_KINDS = (
    "notebook",
    "cell",
    "document",
    "runtime",
    "run",
    "execution",
    "variable",
    "output",
    "console",
    "input",
)
_ITEMS = frozenset({"output", "console", "input", "variable"})
_READ_PROBLEM_STATUS = {
    "invalid-request": 400,
    "not-found": 404,
    "not-acceptable": 406,
    "conflict": 409,
    "too-large": 413,
}


class _Writer(Protocol):
    @property
    def limits(self) -> RecordingLimits: ...

    def add_media(
        self, data: bytes, mimetype: str, *, width: int | None = None, height: int | None = None
    ) -> Media: ...


@dataclass(frozen=True, slots=True)
class ReadSpec:
    """A bound variable, an optional JSON Pointer and ordered representation preferences."""

    variable: str
    pointer: str = ""
    accept: tuple[str, ...] = ()
    size: Size | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.variable, str) or not self.variable:
            raise ValueError("A read needs a variable name.")
        if (
            not isinstance(self.pointer, str)
            or (self.pointer and not self.pointer.startswith("/"))
            or len(self.pointer.encode("utf-8")) > 4096
            or self.pointer.count("/") > 64
            or re.search(r"~(?![01])", self.pointer)
        ):
            raise ValueError("A read needs a JSON Pointer with at most 64 tokens and 4096 bytes.")
        if self.size is not None and not isinstance(self.size, Size):
            raise TypeError("size must be a Size.")
        if isinstance(self.accept, str):
            raise TypeError("accept must be a sequence of media types.")
        accepted = tuple(
            mime if mime == "*/*" else normalize_accept((mime,))[0] for mime in self.accept
        )
        if len(accepted) > 32 or len(set(accepted)) != len(accepted):
            raise ValueError("A read accepts at most 32 distinct media types.")
        object.__setattr__(self, "accept", accepted)


def _freeze(
    frames: Sequence[HostEvent],
    notebook_id: str,
    *,
    document_etag: str,
    runtime_id: str | None,
    operations: Sequence[str],
    outputs: Literal["all"] | tuple[str, ...],
    required_variables: set[str],
) -> tuple[Event, ...]:
    cells = {f.data["cell"]["id"]: f.data["cell"] for f in frames if f.kind == "cell"}
    selected = cells.keys() if outputs == "all" else set(outputs)
    missing = sorted(selected - cells.keys())
    if missing:
        raise HostError("not-found", f"Unknown output cell IDs: {', '.join(missing)}.")
    executions = {
        row["id"]: row
        for f in frames
        if f.kind == "execution"
        if (row := f.data["execution"])["cell_id"] in cells
    }
    variables = {
        row["name"]: row
        for f in frames
        if f.kind == "variable"
        if (row := f.data["variable"])["execution_id"] in executions
    }
    required = {row["id"] for row in executions.values() if row["cell_id"] in selected}
    required.update(
        variables[name]["execution_id"] for name in required_variables if name in variables
    )
    pending = list(required)
    while pending:
        row = executions[pending.pop()]
        cell = cells[row["cell_id"]]
        if row["state"]["status"] != "completed":
            raise HostError("conflict", "The notebook has an unfinished cell.")
        if row["code_fingerprint"] != cell["code_fingerprint"]:
            raise HostError("conflict", f"Cell {cell['id']!r} has outdated results.")
        for name, revision in row["state"]["depends_on"].items():
            variable = variables.get(name)
            if (None if variable is None else variable["revision"]) != revision:
                raise HostError("conflict", f"Cell {cell['id']!r} has outdated results.")
            if variable is not None and variable["execution_id"] not in required:
                required.add(variable["execution_id"])
                pending.append(variable["execution_id"])
    rows: list[Event] = []
    seen_document = False
    current = None
    for f in frames:
        kind = f.kind
        if kind == "ready":
            rows.append(Event("ready", {}, f.id))
            continue
        if kind not in _KINDS:
            continue
        row = f.data[kind]
        if kind == "runtime":
            status = row["state"]["status"]
            if status == "ready":
                current = row["id"]
            elif status != "ended":
                raise HostError("conflict", "The notebook runtime is changing state.")
        if kind == "document":
            seen_document = row["notebook_id"] == notebook_id and row["etag"] == document_etag
        if kind == "run":
            if row["state"]["status"] != "completed":
                raise HostError("conflict", "The notebook has unfinished work.")
            if row["origin"]["kind"] == "code":
                continue
        if kind == "execution" and row["id"] not in executions:
            continue
        if kind in _ITEMS and row["execution_id"] not in executions:
            continue
        if (
            kind in {"output", "console"}
            and executions[row["execution_id"]]["cell_id"] not in selected
        ):
            continue
        if kind == "notebook":
            path = row.get("path")
            row = {
                **row,
                "operations": list(operations),
                "path": PurePosixPath(path.replace("\\", "/")).name
                if isinstance(path, str)
                else None,
            }
        rows.append(Event(kind, {kind: row}, f.id))
    if not seen_document or current != runtime_id:
        raise HostError("conflict", "The document or runtime changed during recording.")
    return tuple(rows)


def _signature(events: Sequence[Event]) -> dict[tuple[str, str], bytes]:
    # Each new subscription has its own ready cursor, even when the notebook
    # records are identical. Compare retained records by identity and content.
    return {
        (e.kind, str(e.data[e.kind].get("id", ""))): hashlib.sha256(
            canonical_bytes(e.data)
        ).digest()
        for e in events
        if e.kind != "ready"
    }


def _inline(data: str, mimetype: str) -> bytes:
    if text_media(mimetype):
        return data.encode("utf-8")
    if data.startswith("data:"):
        head, sep, data = data.partition(",")
        if not sep or head.lower() != f"data:{mimetype};base64":
            raise HostError("invalid-response", "The host returned an invalid binary data URL.")
    try:
        return base64.b64decode(data, validate=True)
    except ValueError as error:
        raise HostError("invalid-response", "The host returned invalid base64 media.") from error


async def _frames(
    host: HostClient,
    notebook_id: str,
    outputs: Literal["all"] | tuple[str, ...],
    *,
    include_code: bool,
    max_bytes: int,
) -> tuple[HostEvent, ...]:
    # An item names its execution, and the execution names its cell. The host's
    # stream filters by kind. Resolve ownership before retaining display items.
    event_limit = max(40 * 1024 * 1024, max_bytes)
    owners: dict[str, str | None] = {}
    kinds = _KINDS
    if outputs == ():
        kinds = tuple(kind for kind in kinds if kind not in {"output", "console"})
    else:
        for event in await host.snapshot(
            notebook_id, kinds=("execution",), max_bytes=max(128 * 1024 * 1024, max_bytes)
        ):
            if event.kind == "execution":
                execution = event.data["execution"]
                owners[execution["id"]] = execution["cell_id"]
    kept: list[HostEvent] = []
    size = 0
    selected = None if outputs == "all" else frozenset(outputs)
    async with host.events(notebook_id, kinds=kinds, max_event_bytes=event_limit) as stream:
        async for event in stream:
            kind = event.kind
            if kind == "ready":
                return (*kept, event)
            if kind == "reset":
                raise HostError("conflict", "The host reset the recording snapshot.")
            if kind not in kinds:
                continue
            row = event.data[kind]
            if (
                kind == "run"
                and row["origin"]["kind"] == "code"
                and row["state"]["status"] == "completed"
            ):
                continue
            if kind == "execution":
                owners[row["id"]] = row["cell_id"]
                if row["cell_id"] is None:
                    continue
            if kind in {"output", "console"}:
                owner = row["execution_id"]
                if owner not in owners:
                    raise HostError("conflict", "The snapshot contains an unbound display item.")
                if owners[owner] is None or (
                    selected is not None and owners[owner] not in selected
                ):
                    continue
            if kind == "cell" and not include_code:
                event = HostEvent(kind, {kind: {**row, "code": None}}, event.id)
            size += len(msgspec.json.encode(event.data))
            if size > max_bytes:
                raise HostError("too-large", "The retained notebook snapshot exceeds member_bytes.")
            kept.append(event)
    raise HostError("unreachable", "The host closed the recording snapshot before ready.")


async def capture_state(
    host: HostClient,
    notebook_id: str,
    reads: Mapping[str, ReadSpec],
    controls: Mapping[str, LiveControl],
    *,
    inputs: JsonObject,
    document_etag: str,
    runtime_id: str | None,
    writer: _Writer,
    widgets: bool,
    include_code: bool = False,
    record_read_problems: bool = False,
    outputs: Literal["all"] | tuple[str, ...] = "all",
    extend: Callable[[RecordedState], Awaitable[Mapping[str, Extension]]] | None = None,
) -> RecordedState:
    operations: list[str] = []
    if reads:
        operations.append("studio.variable.read")
    if widgets:
        operations.append("studio.widget.read")
    if controls:
        operations.append("studio.widget.send")

    async def snapshot() -> tuple[Event, ...]:
        try:
            with anyio.fail_after(host.timeout):
                frames = await _frames(
                    host,
                    notebook_id,
                    outputs,
                    include_code=include_code,
                    max_bytes=writer.limits.member_bytes,
                )
        except TimeoutError as error:
            raise HostError("timeout", "The recording snapshot timed out.") from error
        except HostError as error:
            if error.code != "too-large":
                raise
            raise HostError(
                "too-large",
                "The snapshot exceeds the recording budget. Increase RecordingLimits.member_bytes "
                "to retain this state or inspect a larger host event.",
            ) from error
        return _freeze(
            frames,
            notebook_id,
            document_etag=document_etag,
            runtime_id=runtime_id,
            operations=operations,
            outputs=outputs,
            required_variables={read.variable for read in reads.values()} | set(controls),
        )

    notebook = await snapshot()
    signature = _signature(notebook)
    variables = {
        event.data["variable"]["name"]: event.data["variable"]
        for event in notebook
        if event.kind == "variable"
    }
    frozen_widgets = None
    bindings = {}
    paths: set[str] = set()
    safe_controls = {control.object_id for control in controls.values()}
    if widgets or controls:
        live = await host.widgets.read(notebook_id)
        if live.runtime_id != runtime_id:
            raise HostError("runtime-changed", "Widget state belongs to a different runtime.")
        for name, binding in controls.items():
            row = variables.get(name)
            if row is None or (row["id"], row["revision"]) != (
                binding.variable_id,
                msgspec.to_builtins(binding.revision),
            ):
                raise HostError("conflict", f"Control {name!r} changed before capture.")
            if canonical_bytes(
                live.values.get(binding.object_id, binding.initial)
            ) != canonical_bytes(inputs[name]):
                raise HostError("conflict", f"Control {name!r} no longer holds the selected value.")
            bindings[name] = Control(binding.object_id, binding.domain)
        frozen_widgets = WidgetState(live.runtime_id, live.values, live.models)
        if widgets:
            paths.update(data_files(live.models))
    for event in notebook:
        if event.kind == "output":
            media = event.data["output"].get("media")
        elif event.kind == "console":
            media = event.data["console"]["content"].get("media")
        else:
            continue
        if media is not None and text_media(media["mimetype"]):
            paths.update(
                media_files(
                    media["data"].encode("utf-8"), media["mimetype"], control_ids=safe_controls
                )
            )

    captured = {}
    problems = {}
    for name, request in reads.items():
        row = variables.get(request.variable)
        if row is None:
            if record_read_problems:
                continue
            raise HostError("not-found", f"The notebook has no variable {request.variable!r}.")
        try:
            read = await host.read_value(
                notebook_id,
                row["id"],
                pointer=request.pointer,
                accept=request.accept,
                size=request.size,
                max_bytes=writer.limits.member_bytes,
            )
        except HostError as error:
            if (
                not record_read_problems
                or error.problem is None
                or error.problem["status"] != _READ_PROBLEM_STATUS.get(error.code)
                or error.problem["type"] != f"urn:marimo:problem:{error.code}"
            ):
                raise
            problems[name] = RecordedReadProblem(
                request.variable,
                row["id"],
                request.pointer,
                request.accept,
                msgspec.convert(row["revision"], type=Revision),
                msgspec.convert(error.problem, type=ReadProblem),
            )
            continue
        if read.variable_id != row["id"] or msgspec.to_builtins(read.revision) != row["revision"]:
            raise HostError("conflict", f"Variable {request.variable!r} changed during capture.")
        value = read.content
        data = (
            await host.read_media(notebook_id, value, max_bytes=writer.limits.member_bytes)
            if isinstance(value, MediaHandle)
            else _inline(value.data, value.mimetype)
        )
        ref = writer.add_media(data, value.mimetype, width=value.width, height=value.height)
        captured[name] = RecordedRead(
            request.variable,
            read.variable_id,
            request.pointer,
            request.accept,
            Revision(read.revision.execution_id, read.revision.update),
            ref,
        )
        paths.update(media_files(data, value.mimetype, control_ids=safe_controls))
    files: dict[str, Media] = {}
    while paths:
        path = paths.pop()
        if path in files:
            continue
        content_type, data = await host.read_file(
            notebook_id, path, max_bytes=writer.limits.member_bytes
        )
        mime = content_type.partition(";")[0].strip().lower()
        files[path] = writer.add_media(data, mime)
        paths.update(media_files(data, mime, parent=path))
    widget_state = None
    if widgets and frozen_widgets is not None:
        values = {
            key: value for key, value in frozen_widgets.values.items() if key in safe_controls
        }
        widget_state = WidgetState(frozen_widgets.runtime_id, values, frozen_widgets.models)
    state = RecordedState(notebook, bindings, widget_state, captured, files, {}, problems)
    if extend is not None:
        state = msgspec.structs.replace(state, extensions=dict(await extend(state)))
    if frozen_widgets is not None:
        latest = await host.widgets.read(notebook_id)
        if canonical_bytes(msgspec.to_builtins(frozen_widgets)) != canonical_bytes(
            msgspec.to_builtins(WidgetState(latest.runtime_id, latest.values, latest.models))
        ):
            raise HostError("conflict", "Widget state changed while reading notebook results.")
    if _signature(await snapshot()) != signature:
        raise HostError("conflict", "Notebook results changed during recording.")
    return state
