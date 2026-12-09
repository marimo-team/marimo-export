"""Capture a finite notebook state space through its host surface."""

from __future__ import annotations

import copy
import os
import warnings
from collections.abc import (
    Awaitable,
    Callable,
    Collection,
    Generator,
    Iterable,
    Mapping,
    Sequence,
)
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from threading import Lock
from typing import Literal

import anyio

from marimo_export._json import JsonObject, json_object
from marimo_export.delivery import DeliveryResult, stage
from marimo_export.host import HostClient, HostError, HostEvent
from marimo_export.host.experimental import (
    ClosedDriver,
    HostAdapter,
    HostDrivers,
    require_driver,
    resolve_drivers,
)
from marimo_export.operation import export, settled
from marimo_export.recording import (
    Extension,
    Media,
    Recording,
    RecordingLimits,
    open_recording,
)
from marimo_export.recording._model import (
    EventRecord,
    Manifest,
    ProvenanceRecord,
    RecordedState,
    SourceRecord,
    StateEntry,
)
from marimo_export.spec import StateSpace
from marimo_export.values import ReadSpec, Rules

from ._capture import capture_state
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
def _claim(host: HostClient, notebook_id: str) -> Generator[None, None, None]:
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
    frames: tuple[HostEvent, ...], notebook_id: str
) -> tuple[tuple[EventRecord, ...], str | None]:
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
            catalog.append(EventRecord(kind, {}, event.id))
        elif kind in {"host", "project", "notebook"}:
            item = json_object(event.data[kind])
            if kind == "project" and item.get("id") != notebook.get("project_id"):
                continue
            if kind == "notebook" and item.get("id") != notebook_id:
                continue
            if kind == "project":
                item["root"] = None
            item_path = item.get("path")
            if kind == "notebook" and isinstance(item_path, str):
                item["path"] = PurePosixPath(item_path.replace("\\", "/")).name
            item["operations"] = []
            catalog.append(EventRecord(kind, {kind: item}, event.id))
    path = notebook.get("path")
    return tuple(catalog), PurePosixPath(path.replace("\\", "/")).name if isinstance(
        path, str
    ) else None


async def record(
    host: HostClient,
    notebook_id: str,
    destination: str | os.PathLike[str],
    *,
    states: StateSpace | None = None,
    reads: Mapping[str, ReadSpec] | None = None,
    rules: Sequence[Rules] = (),
    outputs: Collection[str] | Literal["all"] = "all",
    limits: RecordingLimits | None = None,
    ordinary: Collection[str] = (),
    widgets: bool | None = None,
    include_code: bool = False,
    record_read_problems: bool = False,
    extensions: Mapping[str, Extension] | None = None,
    extend_state: StateExtensions | None = None,
    replace: bool = False,
    restore: bool = True,
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
) -> Recording:
    """Record the selected notebook states and publish a verified recording directory.

    Inputs, ordinary overrides, value reads, and referenced files go through
    the drivers that `resolve_drivers` binds from `drivers`, `adapters`, the
    client's adapters, registered adapters, and the built-in marimo adapter.
    `rules` apply to every read ahead of the default rules. Before any input
    changes, the bound value reader's `check` receives every read and the
    session rules, and its `HostError` ends the recording.
    `widgets` defaults to capturing widget state when an input driver binds
    and the notebook has a runtime.
    """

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
    session_rules = tuple(rules)
    if isinstance(rules, Rules) or any(not isinstance(item, Rules) for item in session_rules):
        raise TypeError("rules must be a sequence of Rules.")
    if widgets is not None and not isinstance(widgets, bool):
        raise TypeError("widgets must be a boolean or None.")
    if not isinstance(include_code, bool):
        raise TypeError("include_code must be a boolean.")
    if not isinstance(record_read_problems, bool):
        raise TypeError("record_read_problems must be a boolean.")
    if not isinstance(restore, bool):
        raise TypeError("restore must be a boolean.")

    async def publish() -> DeliveryResult:
        with export() as reporter:
            reporter.phase("baseline")
            reporter.host(notebook_id=notebook_id)
            frames = await host.snapshot(kinds=("host", "project", "notebook"))
            resolved = await resolve_drivers(
                host, notebook_id, snapshot=frames, adapters=adapters, drivers=drivers
            )
            if requested_reads:
                require_driver(resolved.values, "read variable values").check(
                    requested_reads, session_rules
                )
            if widgets:
                require_driver(resolved.inputs, "read widget state")
            sources = await host.notebook_files()
            with (
                _claim(host, notebook_id),
                stage(destination, replace=replace, sources=sources) as delivery,
            ):
                writer = RecordingWriter(delivery.path, limits)
                entries: dict[tuple[str, ...], StateEntry] = {}
                async with drive_states(
                    host,
                    notebook_id,
                    states,
                    ordinary=ordinary,
                    drivers=resolved,
                    restore=restore,
                    export=reporter,
                ) as driver:
                    reporter.host(runtime_id=driver.runtime_id)
                    reporter.planned(len(driver.visits))
                    reporter.phase("capture")
                    capture_widgets = (
                        widgets
                        if widgets is not None
                        else (
                            driver.runtime_id is not None
                            and resolved.inputs is not None
                            and not isinstance(resolved.inputs, ClosedDriver)
                        )
                    )
                    catalog, source = _catalog(frames, notebook_id)
                    provenance = ProvenanceRecord(
                        notebook_id,
                        source,
                        driver.document_etag,
                        tuple(
                            SourceRecord(rules.language, rules.sha256) for rules in session_rules
                        ),
                    )
                    for aliases, inputs in driver.visits:
                        reporter.state(aliases[0])
                        bindings = await driver.move(inputs)

                        async def extend(
                            state: RecordedState, vector: JsonObject = inputs
                        ) -> dict[str, Extension]:
                            if extend_state is None:
                                return {}
                            return dict(
                                await extend_state(
                                    ExtensionContext(
                                        json_object(vector), copy.deepcopy(state), writer
                                    )
                                )
                            )

                        state = await capture_state(
                            host,
                            notebook_id,
                            requested_reads,
                            bindings,
                            drivers=resolved,
                            inputs=inputs,
                            document_etag=driver.document_etag,
                            runtime_id=driver.runtime_id,
                            writer=writer,
                            widgets=capture_widgets,
                            include_code=include_code,
                            record_read_problems=record_read_problems,
                            rules=session_rules,
                            outputs=selected,
                            extend=extend if extend_state is not None else None,
                            export=reporter,
                        )
                        ref = await anyio.to_thread.run_sync(writer.add_state, state)
                        entries[aliases] = StateEntry(aliases, inputs, ref)
                        reporter.staged()
                    manifest = Manifest(
                        version=1,
                        provenance=provenance,
                        catalog=catalog,
                        inputs=driver.inputs,
                        outputs=selected,
                        states=tuple(entries[aliases] for aliases, _ in driver.entries),
                        default=driver.default,
                        extensions=dict(extensions or {}),
                    )
                reporter.phase("verify")
                writer.write_manifest(manifest)
                await anyio.to_thread.run_sync(open_recording(delivery.path, limits=limits).verify)
                reporter.phase("publish")
                result = delivery.commit()
                reporter.published(warnings=bool(result.warnings))
        return result

    result = await settled(publish)
    for warning in result.warnings:
        warnings.warn(
            f"{warning.message} {warning.details.get('path', result.path)}",
            RecordingPublicationWarning,
            stacklevel=2,
        )
    return open_recording(result.path, limits=limits)
