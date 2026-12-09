"""Capture a finite notebook state space through its host surface."""

from __future__ import annotations

import copy
import os
import warnings
from collections.abc import Awaitable, Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from threading import Lock
from typing import Literal

import anyio

from marimo_export._json import JsonObject, json_object
from marimo_export.delivery import stage
from marimo_export.host import HostClient, HostError, HostEvent
from marimo_export.recording import (
    Event,
    Extension,
    Manifest,
    Media,
    Provenance,
    RecordedState,
    Recording,
    RecordingLimits,
    StateEntry,
    open_recording,
)
from marimo_export.spec import StateSpace

from ._capture import ReadSpec, capture_state
from ._states import drive_states
from ._writer import RecordingWriter


@dataclass(frozen=True, slots=True)
class ExtensionContext:
    """The captured notebook state and a destination for application media."""

    inputs: JsonObject
    state: RecordedState
    _writer: RecordingWriter = field(repr=False)

    def media(
        self, data: bytes, mimetype: str, *, width: int | None = None, height: int | None = None
    ) -> Media:
        return self._writer.add_media(data, mimetype, width=width, height=height)


StateExtensions = Callable[[ExtensionContext], Awaitable[Mapping[str, Extension]]]


class RecordingPublicationWarning(RuntimeWarning):
    """The recording was published and a post-commit filesystem operation failed."""


_ACTIVE: set[tuple[HostClient, str]] = set()
_ACTIVE_LOCK = Lock()


@contextmanager
def _claim(host: HostClient, notebook_id: str) -> Iterator[None]:
    # Overlapping state plans on this connection would restore each other's temporary inputs.
    key = (host, notebook_id)
    with _ACTIVE_LOCK:
        if key in _ACTIVE:
            raise HostError("conflict", "This client is already recording the notebook.")
        _ACTIVE.add(key)
    try:
        yield
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE.remove(key)


def _catalog(
    frames: tuple[HostEvent, ...], notebook_id: str, operations: list[str]
) -> tuple[tuple[Event, ...], str | None]:
    notebook = next(
        (
            event.data["notebook"]
            for event in frames
            if event.kind == "notebook" and event.data["notebook"].get("id") == notebook_id
        ),
        None,
    )
    if notebook is None:
        raise HostError("not-found", "The selected notebook is missing from the catalog.")
    catalog = []
    for event in frames:
        kind = event.kind
        if kind == "ready":
            catalog.append(Event(kind, {}, event.id))
        elif kind in {"host", "project", "notebook"}:
            item = json_object(event.data[kind])
            if kind == "project" and item.get("id") != notebook.get("project_id"):
                continue
            if kind == "notebook" and item.get("id") != notebook_id:
                continue
            if kind == "project":
                item["root"] = None
            if kind == "notebook" and isinstance(item.get("path"), str):
                item["path"] = PurePosixPath(str(item["path"]).replace("\\", "/")).name
            item["operations"] = [] if kind == "project" else operations
            catalog.append(Event(kind, {kind: item}, event.id))
    path = notebook.get("path")
    return tuple(catalog), PurePosixPath(path.replace("\\", "/")).name if isinstance(
        path, str
    ) else None


def _catalog_path(frames: tuple[HostEvent, ...], notebook_id: str) -> Path | None:
    roots = {
        f.data["project"]["id"]: f.data["project"].get("root")
        for f in frames
        if f.kind == "project"
    }
    for frame in frames:
        if frame.kind == "notebook" and frame.data["notebook"].get("id") == notebook_id:
            book = frame.data["notebook"]
            root, path = roots.get(book.get("project_id")), book.get("path")
            if isinstance(root, str) and Path(root).is_absolute() and isinstance(path, str):
                return Path(root) / path
    return None


async def record(
    host: HostClient,
    notebook_id: str,
    destination: str | os.PathLike[str],
    *,
    states: StateSpace | None = None,
    reads: Mapping[str, ReadSpec] | None = None,
    outputs: Collection[str] | Literal["all"] = "all",
    limits: RecordingLimits | None = None,
    ordinary: Collection[str] = (),
    widgets: bool | None = None,
    include_code: bool = False,
    extensions: Mapping[str, Extension] | None = None,
    extend_state: StateExtensions | None = None,
    replace: bool = False,
) -> Recording:
    """Record the selected notebook states and publish a verified recording directory."""

    if states is not None and not isinstance(states, StateSpace):
        raise TypeError("states must be a StateSpace.")
    selected: tuple[str, ...] | Literal["all"]
    if isinstance(outputs, str):
        if outputs != "all":
            raise ValueError("outputs must be 'all' or a collection of cell IDs.")
        selected = "all"
    else:
        selected = tuple(outputs)
        if any(not isinstance(cell, str) or not cell for cell in selected) or len(
            set(selected)
        ) != len(selected):
            raise ValueError("Selected output cells must be distinct nonempty IDs.")
    limits = RecordingLimits() if limits is None else limits
    if not isinstance(limits, RecordingLimits):
        raise TypeError("limits must be a RecordingLimits.")
    requested_reads = dict(reads or {})
    if any(
        not isinstance(name, str) or not name or not isinstance(spec, ReadSpec)
        for name, spec in requested_reads.items()
    ):
        raise TypeError("reads must map nonempty names to ReadSpec instances.")
    if widgets is not None and not isinstance(widgets, bool):
        raise TypeError("widgets must be a boolean or None.")
    if not isinstance(include_code, bool):
        raise TypeError("include_code must be a boolean.")
    caps = await host.capabilities(notebook_id)
    operations = set()
    if requested_reads:
        operations.add("studio.variable.read")
    if widgets:
        operations.add("studio.widget.read")
    await host.require(notebook_id, operations)
    frames = await host.snapshot(kinds=("host", "project", "notebook"))
    sources = [_catalog_path(frames, notebook_id)]
    if host.owns(notebook_id):
        sources.append(host._source)
    with (
        _claim(host, notebook_id),
        stage(
            destination, replace=replace, sources=(path for path in sources if path is not None)
        ) as delivery,
    ):
        writer = RecordingWriter(delivery.path, limits)
        entries = []
        async with drive_states(host, notebook_id, states, ordinary=ordinary) as driver:
            capture_widgets = (
                widgets
                if widgets is not None
                else (
                    "studio.widget.read" in caps.served
                    or (driver.runtime_id is not None and "studio.widget.read" in caps.emulated)
                )
            )
            playback = ["studio.variable.read"] if requested_reads else []
            if capture_widgets:
                playback.append("studio.widget.read")
            if "control" in driver.inputs.values():
                playback.append("studio.widget.send")
            catalog, source = _catalog(frames, notebook_id, playback)
            provenance = Provenance(notebook_id, source, driver.document_etag)
            for aliases, inputs in driver.entries:
                bindings = await driver.move(inputs)

                async def extend(
                    state: RecordedState, vector: JsonObject = inputs
                ) -> dict[str, Extension]:
                    if extend_state is None:
                        return {}
                    return dict(
                        await extend_state(
                            ExtensionContext(json_object(vector), copy.deepcopy(state), writer)
                        )
                    )

                state = await capture_state(
                    host,
                    notebook_id,
                    requested_reads,
                    bindings,
                    inputs=inputs,
                    document_etag=driver.document_etag,
                    runtime_id=driver.runtime_id,
                    writer=writer,
                    widgets=capture_widgets,
                    include_code=include_code,
                    outputs=selected,
                    extend=extend if extend_state is not None else None,
                )
                ref = await anyio.to_thread.run_sync(writer.add_state, state)
                entries.append(StateEntry(aliases, inputs, ref))
            manifest = Manifest(
                version=1,
                provenance=provenance,
                catalog=catalog,
                inputs=driver.inputs,
                outputs=selected,
                states=tuple(entries),
                default=driver.default,
                extensions=dict(extensions or {}),
            )
        writer.write_manifest(manifest)
        await anyio.to_thread.run_sync(open_recording(delivery.path, limits=limits).verify)
        result = delivery.commit()
    for warning in result.warnings:
        warnings.warn(
            f"{warning.message} {warning.details.get('path', result.path)}",
            RecordingPublicationWarning,
            stacklevel=2,
        )
    return open_recording(result.path, limits=limits)
