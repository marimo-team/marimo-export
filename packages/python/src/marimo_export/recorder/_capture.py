"""Capture one settled notebook state and its referenced files over the host protocol."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import PurePosixPath
from typing import Literal, Protocol

import anyio
import msgspec

from marimo_export._json import JsonObject, canonical_bytes
from marimo_export.host import HostClient, HostError, HostEvent, MediaHandle
from marimo_export.host.experimental import Control, HostDrivers, InputSnapshot, require_driver
from marimo_export.operation import DETACHED, Export
from marimo_export.recording import Extension, Media, RecordingLimits
from marimo_export.recording._model import (
    ControlRecord,
    EventRecord,
    ReadProblemRecord,
    RecordedRead,
    RecordedReadProblem,
    RecordedState,
    RevisionRecord,
    SourceRecord,
    WidgetRecord,
)
from marimo_export.values import ReadSpec, Rules, Transform, is_text

from ._controls import media_controls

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
# The read problem table of the recording specification: a missing value, no
# acceptable representation, and every acceptable representation too large
# are properties of the value in that state. Every other failure fails the
# capture.
_RECORDED_STATUSES = frozenset({404, 406, 413})


def _recorded_problem(problem: JsonObject) -> ReadProblemRecord:
    """Keep a problem's type, title, and status, and fold its path and fix into the detail."""
    detail = problem.get("detail")
    parts = [detail] if isinstance(detail, str) and detail else []
    for label, key in (("Path", "path"), ("Fix", "fix")):
        value = problem.get(key)
        if isinstance(value, str) and value and all(value not in part for part in parts):
            parts.append(f"{label}: {value}.")
    recorded = {key: problem[key] for key in ("type", "title", "status")}
    if parts:
        recorded["detail"] = " ".join(parts)
    return msgspec.convert(recorded, type=ReadProblemRecord)


class _Writer(Protocol):
    @property
    def limits(self) -> RecordingLimits: ...

    def add_media(
        self, data: bytes, mimetype: str, *, width: int | None = None, height: int | None = None
    ) -> Media: ...


def _source(transform: Transform | None) -> SourceRecord | msgspec.UnsetType:
    if transform is None:
        return msgspec.UNSET
    return SourceRecord(transform.language, transform.sha256)


def _freeze(
    frames: Sequence[HostEvent],
    notebook_id: str,
    *,
    document_etag: str,
    runtime_id: str | None,
    outputs: Literal["all"] | tuple[str, ...],
    required_variables: set[str],
) -> tuple[EventRecord, ...]:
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
    rows: list[EventRecord] = []
    seen_document = False
    current = None
    for f in frames:
        kind = f.kind
        if kind == "ready":
            rows.append(EventRecord("ready", {}, f.id))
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
                "operations": [],
                "path": PurePosixPath(path.replace("\\", "/")).name
                if isinstance(path, str)
                else None,
            }
        rows.append(EventRecord(kind, {kind: row}, f.id))
    if not seen_document or current != runtime_id:
        raise HostError("conflict", "The document or runtime changed during recording.")
    return tuple(rows)


def _signature(events: Sequence[EventRecord]) -> dict[tuple[str, str], bytes]:
    # Each new subscription has its own ready cursor, even when the notebook
    # records are identical. Compare retained records by identity and content.
    return {
        (e.kind, str(e.data[e.kind].get("id", ""))): hashlib.sha256(
            canonical_bytes(e.data)
        ).digest()
        for e in events
        if e.kind != "ready"
    }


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
    controls: Mapping[str, Control],
    *,
    drivers: HostDrivers,
    inputs: JsonObject,
    document_etag: str,
    runtime_id: str | None,
    writer: _Writer,
    widgets: bool,
    include_code: bool = False,
    record_read_problems: bool = False,
    rules: tuple[Rules, ...] = (),
    outputs: Literal["all"] | tuple[str, ...] = "all",
    extend: Callable[[RecordedState], Awaitable[Mapping[str, Extension]]] | None = None,
    export: Export = DETACHED,
) -> RecordedState:
    names = tuple(controls)

    async def input_state() -> InputSnapshot:
        inputs = require_driver(drivers.inputs, "read input controls")
        live = await inputs.read_state(notebook_id, names=names)
        if live.runtime_id is not None and live.runtime_id != runtime_id:
            raise HostError("runtime-changed", "Widget state belongs to a different runtime.")
        return live

    def frozen(live: InputSnapshot) -> bytes:
        return canonical_bytes(
            {
                "widgets": None if live.widgets is None else msgspec.to_builtins(live.widgets),
                "controls": {name: msgspec.to_builtins(c) for name, c in live.controls.items()},
                "values": dict(live.values),
            }
        )

    async def snapshot() -> tuple[EventRecord, ...]:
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
    live = None
    bindings = {}
    paths: set[str] = set()
    resources = drivers.resources
    safe_controls = {control.object_id for control in controls.values()}

    def scan(data: bytes, mimetype: str, found: set[str], parent: str | None = None) -> None:
        media_controls(data, mimetype, found)
        if resources is not None:
            paths.update(resources.references(data, mimetype, parent=parent))

    if widgets or controls:
        live = await input_state()
        for name, binding in controls.items():
            row = variables.get(name)
            if (
                row is None
                or (row["id"], row["revision"])
                != (binding.variable_id, msgspec.to_builtins(binding.revision))
                or live.controls.get(name) != binding
            ):
                raise HostError("conflict", f"Control {name!r} changed before capture.")
            if canonical_bytes(live.values[name]) != canonical_bytes(inputs[name]):
                raise HostError("conflict", f"Control {name!r} no longer holds the selected value.")
            bindings[name] = ControlRecord(binding.object_id, binding.domain)
        if widgets and live.widgets is not None:
            scan(msgspec.json.encode(live.widgets.models), "application/json", set())
    for event in notebook:
        if event.kind == "output":
            media = event.data["output"].get("media")
        elif event.kind == "console":
            media = event.data["console"]["content"].get("media")
        else:
            continue
        if media is not None and is_text(media["mimetype"]):
            scan(media["data"].encode("utf-8"), media["mimetype"], safe_controls)

    captured = {}
    problems = {}
    for name, request in reads.items():
        try:
            row = variables.get(request.variable)
            if row is None:
                missing = HostError(
                    "not-found", f"The notebook has no variable {request.variable!r}."
                )
                if not record_read_problems:
                    raise missing
                export.read_failure(name, missing, "omitted")
                continue
            try:
                read = await require_driver(drivers.values, "read variable values").read(
                    notebook_id,
                    row["id"],
                    variable_name=request.variable,
                    pointer=request.pointer,
                    transform=request.transform,
                    accept=request.accept,
                    size=request.size,
                    rules=rules,
                    max_bytes=writer.limits.member_bytes,
                )
            except HostError as error:
                if (
                    not record_read_problems
                    or error.problem is None
                    or error.problem["status"] not in _RECORDED_STATUSES
                ):
                    raise
                problems[name] = RecordedReadProblem(
                    variable=request.variable,
                    variable_id=row["id"],
                    pointer=request.pointer,
                    transform=_source(request.transform),
                    accept=request.accept,
                    revision=msgspec.convert(row["revision"], type=RevisionRecord),
                    problem=_recorded_problem(error.problem),
                )
                export.read_failure(name, error, "recorded")
                continue
            if (
                read.variable_id != row["id"]
                or msgspec.to_builtins(read.revision) != row["revision"]
            ):
                raise HostError(
                    "conflict", f"Variable {request.variable!r} changed during capture."
                )
            value = read.content
            data = (
                await require_driver(drivers.values, "read variable values").read_media(
                    notebook_id, value, max_bytes=writer.limits.member_bytes
                )
                if isinstance(value, MediaHandle)
                else value.decoded()
            )
            ref = writer.add_media(data, value.mimetype, width=value.width, height=value.height)
            captured[name] = RecordedRead(
                variable=request.variable,
                variable_id=read.variable_id,
                pointer=request.pointer,
                transform=_source(request.transform),
                accept=request.accept,
                accepted=read.accepted,
                revision=RevisionRecord(read.revision.execution_id, read.revision.update),
                media=ref,
            )
            scan(data, value.mimetype, safe_controls)
        except Exception as error:
            export.read_failure(name, error, "fatal")
            raise
    files: dict[str, Media] = {}
    while paths:
        path = paths.pop()
        if path in files:
            continue
        content_type, data = await require_driver(resources, "read referenced files").read_file(
            notebook_id, path, max_bytes=writer.limits.member_bytes
        )
        mime = content_type.partition(";")[0].strip().lower()
        files[path] = writer.add_media(data, mime)
        scan(data, mime, set(), parent=path)
    widget_state = None
    if widgets and live is not None and live.widgets is not None:
        values = {key: value for key, value in live.widgets.values.items() if key in safe_controls}
        widget_state = WidgetRecord(live.widgets.runtime_id, values, live.widgets.models)
    state = RecordedState(notebook, bindings, widget_state, captured, files, {}, problems)
    if extend is not None:
        state = msgspec.structs.replace(state, extensions=dict(await extend(state)))
    if live is not None and frozen(await input_state()) != frozen(live):
        raise HostError("conflict", "Widget state changed while reading notebook results.")
    if _signature(await snapshot()) != signature:
        raise HostError("conflict", "Notebook results changed during recording.")
    return state
