"""Open a recording, select its states, and read their verified media."""

from __future__ import annotations

import builtins
import errno
import hashlib
import os
import stat
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Literal

import msgspec

from marimo_export._json import JsonValue, decode_json, json_value
from marimo_export._secure_io import SecureReadError, SecureReadLimitError, read_relative_file
from marimo_export.values import negotiate
from marimo_export.wire import (
    FrozenJsonObject,
    FrozenJsonValue,
    canonical_json_bytes,
    freeze_json,
)

from ._model import (
    BlobRef,
    EventRecord,
    Extension,
    Manifest,
    Media,
    ReadProblem,
    RecordedState,
    RecordingError,
    RecordingLimits,
    SourceRecord,
    StateEntry,
    decode_document,
    extension_media,
)

InputKind = Literal["control", "ordinary"]
_Load = Callable[[str, BlobRef], bytes]


@dataclass(frozen=True, slots=True)
class MediaInfo:
    """The type, size, and optional pixel dimensions of recorded media."""

    mimetype: str
    size: int
    width: int | None = None
    height: int | None = None


@dataclass(frozen=True, slots=True)
class MediaValue:
    """Recorded media bytes whose size and SHA-256 digest the reader verified."""

    mimetype: str
    size: int
    bytes: builtins.bytes = field(repr=False)
    width: int | None = None
    height: int | None = None

    def text(self) -> str:
        """Decode the bytes as UTF-8."""
        try:
            return self.bytes.decode("utf-8")
        except UnicodeDecodeError as error:
            raise RecordingError(f"The media is not UTF-8 text: {error}") from error

    def json(self) -> JsonValue:
        """Parse the bytes as portable JSON."""
        try:
            return decode_json(self.bytes, "media")
        except ValueError as error:
            raise RecordingError(f"The media is not JSON: {error}") from error


@dataclass(frozen=True, slots=True)
class Revision:
    """The execution and update a read was bound to."""

    execution_id: str
    update: int


@dataclass(frozen=True, slots=True)
class SourceInfo:
    """The language and SHA-256 identity of a transform or rules source."""

    language: str
    sha256: str


@dataclass(frozen=True, slots=True)
class ReadInfo:
    """How a named read selected its value, and the media it recorded.

    `accepted` is the entry of `accept` that produced the media: a concrete
    media type for data, or `*/*` for the display form. `transform` identifies
    the read's transform, or is `None`.
    """

    variable: str
    variable_id: str
    pointer: str
    transform: SourceInfo | None
    accept: tuple[str, ...]
    accepted: str
    revision: Revision
    media: MediaInfo


@dataclass(frozen=True, slots=True)
class ReadProblemInfo:
    """How a named read selected its value, and the problem the host answered.

    The problem answers every entry of `accept`, or `*/*` when `accept` is empty.
    """

    variable: str
    variable_id: str
    pointer: str
    transform: SourceInfo | None
    accept: tuple[str, ...]
    revision: Revision
    problem: ReadProblem


@dataclass(frozen=True, slots=True)
class Event:
    """One recorded host event."""

    kind: str
    id: str | None
    data: FrozenJsonObject


@dataclass(frozen=True, slots=True)
class ControlBinding:
    """The widget that holds a control input, and the values it accepts."""

    object_id: str
    domain: FrozenJsonObject | None


@dataclass(frozen=True, slots=True)
class WidgetState:
    """Widget values and models in the runtime that produced the state."""

    runtime_id: str
    values: FrozenJsonObject
    models: tuple[FrozenJsonValue, ...]


@dataclass(frozen=True, slots=True)
class NotebookSnapshot:
    """The structural notebook stream of a state, its controls, and its widgets."""

    events: tuple[Event, ...]
    controls: Mapping[str, ControlBinding]
    widgets: WidgetState | None


@dataclass(frozen=True, slots=True)
class StateDescriptor:
    """The aliases and complete input vector of one recorded state."""

    names: tuple[str, ...]
    inputs: FrozenJsonObject


@dataclass(frozen=True, slots=True)
class Provenance:
    """The host notebook the recording came from, and the rules of its reads in session order."""

    notebook_id: str
    source: str | None
    document_etag: str | None
    rules: tuple[SourceInfo, ...]


def _source(record: SourceRecord | msgspec.UnsetType) -> SourceInfo | None:
    return (
        None
        if isinstance(record, msgspec.UnsetType)
        else SourceInfo(record.language, record.sha256)
    )


def _media_info(media: Media) -> MediaInfo:
    return MediaInfo(media.mimetype, media.size, media.width, media.height)


def _media_value(load: _Load, media: Media) -> MediaValue:
    data = load("media", media)
    return MediaValue(media.mimetype, media.size, data, media.width, media.height)


def _events(events: tuple[EventRecord, ...]) -> tuple[Event, ...]:
    return tuple(Event(event.kind, event.id, _freeze_object(event.data)) for event in events)


def _freeze_object(value: Mapping[str, object]) -> FrozenJsonObject:
    frozen = freeze_json(json_value(value))
    assert isinstance(frozen, Mapping)
    return frozen


class ExtensionHandle:
    """Application data in a dotted namespace, with its verified media."""

    __slots__ = ("_load", "_media", "data", "media_names", "namespace")

    def __init__(self, namespace: str, extension: Extension, load: _Load) -> None:
        self.namespace = namespace
        self.data: FrozenJsonValue = freeze_json(json_value(extension.data))
        self.media_names: tuple[str, ...] = tuple(extension.media)
        self._media = extension.media
        self._load = load

    def __repr__(self) -> str:
        return f"ExtensionHandle({self.namespace!r}, media_names={self.media_names!r})"

    def media(self, name: str) -> MediaValue:
        """Read the named media. Raise `RecordingError(code="not_found")` when absent."""
        media = self._media.get(name)
        if media is None:
            raise RecordingError(
                f"Extension {self.namespace!r} has no media {name!r}.", code="not_found"
            )
        return _media_value(self._load, media)

    def media_meta(self, name: str) -> MediaInfo | None:
        media = self._media.get(name)
        return None if media is None else _media_info(media)


def _extension(
    extensions: Mapping[str, Extension], namespace: str, load: _Load
) -> ExtensionHandle | None:
    extension = extensions.get(namespace)
    return None if extension is None else ExtensionHandle(namespace, extension, load)


class State:
    """One recorded notebook state: its reads, files, extensions, and snapshot."""

    __slots__ = ("_document", "_load", "inputs", "names")

    def __init__(
        self,
        names: tuple[str, ...],
        inputs: FrozenJsonObject,
        document: RecordedState,
        load: _Load,
    ) -> None:
        self.names = names
        self.inputs = inputs
        self._document = document
        self._load = load

    def __repr__(self) -> str:
        return f"State(names={self.names!r})"

    @property
    def read_names(self) -> tuple[str, ...]:
        return tuple(self._document.reads)

    @property
    def read_problem_names(self) -> tuple[str, ...]:
        return tuple(self._document.read_problems)

    @property
    def file_paths(self) -> tuple[str, ...]:
        return tuple(self._document.files)

    def read(self, name: str, accept: Iterable[str] | None = None) -> MediaValue:
        """Read the media a named read recorded.

        Without `accept`, return the recorded answer. With `accept`, the
        recorded answer must match an entry as `negotiate` decides. A
        successful read offers its `accepted` entry: a concrete media type
        matches data recorded for that type, and `*/*` or an empty list
        matches a display answer. A recorded problem offers every entry of
        its own `accept`. Raise `RecordingError` with code `read_problem` and
        the problem when a recorded problem matches, `not_acceptable` with
        the `available` entries when no entry matches, and `not_found` when
        no read has the name. A recorded problem makes no entry available, so
        both of its refusals carry an empty `available`.
        """
        document = self._document
        answer = document.reads.get(name)
        failed = document.read_problems.get(name)
        if answer is not None:
            offers = (answer.accepted,)
        elif failed is not None:
            offers = failed.accept or ("*/*",)
        else:
            raise RecordingError(f"The state has no read {name!r}.", code="not_found")
        if accept is not None and negotiate(accept, offers) is None:
            available = offers if answer is not None else ()
            detail = (
                f"The read {name!r} is available as {answer.accepted}."
                if answer is not None
                else f"The read {name!r} recorded a problem for {', '.join(offers)}."
            )
            raise RecordingError(
                f"The read {name!r} answers none of the requested types.",
                code="not_acceptable",
                problem=ReadProblem(
                    "urn:marimo:problem:not-acceptable", "Not acceptable", 406, detail
                ),
                available=available,
            )
        if answer is not None:
            return _media_value(self._load, answer.media)
        info = self.read_problem(name)
        assert info is not None
        raise RecordingError(
            f"The read {name!r} recorded a problem: {info.problem.title}.",
            code="read_problem",
            problem=info.problem,
        )

    def read_meta(self, name: str) -> ReadInfo | None:
        recorded = self._document.reads.get(name)
        if recorded is None:
            return None
        return ReadInfo(
            recorded.variable,
            recorded.variable_id,
            recorded.pointer,
            _source(recorded.transform),
            recorded.accept,
            recorded.accepted,
            Revision(recorded.revision.execution_id, recorded.revision.update),
            _media_info(recorded.media),
        )

    def read_problem(self, name: str) -> ReadProblemInfo | None:
        recorded = self._document.read_problems.get(name)
        if recorded is None:
            return None
        problem = recorded.problem
        return ReadProblemInfo(
            recorded.variable,
            recorded.variable_id,
            recorded.pointer,
            _source(recorded.transform),
            recorded.accept,
            Revision(recorded.revision.execution_id, recorded.revision.update),
            ReadProblem(
                problem.type,
                problem.title,
                problem.status,
                problem.detail if isinstance(problem.detail, str) else None,
            ),
        )

    def file(self, path: str) -> MediaValue:
        """Read a recorded notebook file. Raise `RecordingError(code="not_found")` when absent."""
        media = self._document.files.get(path)
        if media is None:
            raise RecordingError(f"The state has no file {path!r}.", code="not_found")
        return _media_value(self._load, media)

    def file_meta(self, path: str) -> MediaInfo | None:
        media = self._document.files.get(path)
        return None if media is None else _media_info(media)

    def extension(self, namespace: str) -> ExtensionHandle | None:
        return _extension(self._document.extensions, namespace, self._load)

    def extensions(self) -> tuple[str, ...]:
        return tuple(self._document.extensions)

    def snapshot(self) -> NotebookSnapshot:
        document = self._document
        widgets = document.widgets
        return NotebookSnapshot(
            _events(document.notebook),
            MappingProxyType(
                {
                    name: ControlBinding(
                        control.object_id,
                        None if control.domain is None else _freeze_object(control.domain),
                    )
                    for name, control in document.controls.items()
                }
            ),
            None
            if widgets is None
            else WidgetState(
                widgets.runtime_id,
                _freeze_object(widgets.values),
                tuple(freeze_json(json_value(model)) for model in widgets.models),
            ),
        )


class Recording:
    """A verified recording directory whose states and media load on demand."""

    def __init__(
        self, path: str | os.PathLike[str], *, limits: RecordingLimits | None = None
    ) -> None:
        if limits is not None and not isinstance(limits, RecordingLimits):
            raise TypeError("Expected RecordingLimits or None.")
        self._limits = limits if limits is not None else RecordingLimits()
        root = Path(path).expanduser().absolute()
        try:
            info = root.lstat()
        except FileNotFoundError as error:
            raise RecordingError(f"No recording at {root}.", code="not_found") from error
        except OSError as error:
            raise RecordingError(f"Cannot open the recording: {error}") from error
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise RecordingError("The recording root must be a regular directory.")
        try:
            self._root = root.parent.resolve(strict=True) / root.name
            data = read_relative_file(
                self._root, ("recording.json",), max_bytes=self._limits.manifest_bytes
            )
        except SecureReadLimitError as error:
            raise RecordingError(
                f"Cannot open recording.json: {error}", code="limit_exceeded"
            ) from error
        except FileNotFoundError as error:
            raise RecordingError(
                "The recording has no recording.json.", code="not_found"
            ) from error
        except OSError as error:
            if isinstance(error.__cause__, OSError) and error.__cause__.errno == errno.ENOENT:
                raise RecordingError(
                    "The recording has no recording.json.", code="not_found"
                ) from error
            raise RecordingError(f"Cannot open recording.json: {error}") from error
        self._manifest = manifest = decode_document(data, Manifest, "recording.json")
        outputs = manifest.outputs
        self._selected = None if outputs == "all" else frozenset(outputs)
        self._by_name = {alias: entry for entry in manifest.states for alias in entry.names}
        self._by_inputs = {canonical_json_bytes(entry.inputs): entry for entry in manifest.states}
        self._control_names = {name for name, kind in manifest.inputs.items() if kind == "control"}
        self._inputs: Mapping[str, InputKind] = MappingProxyType(dict(manifest.inputs))
        self._states = tuple(
            StateDescriptor(entry.names, _freeze_object(entry.inputs)) for entry in manifest.states
        )
        self._catalog = _events(manifest.catalog)
        provenance = manifest.provenance
        self._provenance = Provenance(
            provenance.notebook_id,
            provenance.source,
            provenance.document_etag,
            tuple(SourceInfo(rules.language, rules.sha256) for rules in provenance.rules),
        )

    def __repr__(self) -> str:
        return f"Recording({str(self._root)!r})"

    @property
    def path(self) -> Path:
        return self._root

    @property
    def default_state(self) -> str:
        """The alias of the state a viewer shows first."""
        return self._manifest.default

    @property
    def inputs(self) -> Mapping[str, InputKind]:
        return self._inputs

    @property
    def states(self) -> tuple[StateDescriptor, ...]:
        return self._states

    @property
    def provenance(self) -> Provenance:
        return self._provenance

    @property
    def outputs(self) -> Literal["all"] | tuple[str, ...]:
        return self._manifest.outputs

    @property
    def catalog(self) -> tuple[Event, ...]:
        return self._catalog

    def state(self, selection: str | Mapping[str, object] | None = None) -> State:
        """Read a state by alias or complete input vector, or the default state.

        Raise `RecordingError(code="not_found")` when no state matches.
        """
        if selection is None:
            selection = self._manifest.default
        if isinstance(selection, str):
            entry = self._by_name.get(selection)
            if entry is None:
                raise RecordingError(f"No state is named {selection!r}.", code="not_found")
        elif isinstance(selection, Mapping):
            try:
                key = canonical_json_bytes(selection)
            except (TypeError, ValueError) as error:
                raise RecordingError(
                    f"The input vector is not portable JSON: {error}", code="not_found"
                ) from error
            entry = self._by_inputs.get(key)
            if entry is None:
                raise RecordingError("No state matches the input vector.", code="not_found")
        else:
            raise TypeError("Expected a state alias, an input vector, or None.")
        document = self._document(entry.state)
        _check_values(entry, document)
        return State(entry.names, _freeze_object(entry.inputs), document, self._read)

    def extension(self, namespace: str) -> ExtensionHandle | None:
        return _extension(self._manifest.extensions, namespace, self._read)

    def extensions(self) -> tuple[str, ...]:
        return tuple(self._manifest.extensions)

    def _document(self, ref: BlobRef) -> RecordedState:
        label = f"{ref.sha256}.json"
        document = decode_document(self._read("states", ref), RecordedState, label)
        if document.controls.keys() != self._control_names:
            raise RecordingError("State controls must match the manifest's control inputs.")
        if self._selected is not None:
            _check_outputs(document, self._selected)
        return document

    def _read(self, directory: str, ref: BlobRef) -> bytes:
        name = f"{ref.sha256}.json" if directory == "states" else ref.sha256
        try:
            data = read_relative_file(
                self._root,
                (directory, name),
                expected_size=ref.size,
                max_bytes=self._limits.member_bytes,
            )
        except SecureReadLimitError as error:
            raise RecordingError(
                f"Cannot read {directory}/{name}: {error}", code="limit_exceeded"
            ) from error
        except (SecureReadError, OSError) as error:
            raise RecordingError(
                f"Cannot read {directory}/{name}: {error}", code="integrity"
            ) from error
        if hashlib.sha256(data).hexdigest() != ref.sha256:
            raise RecordingError(f"SHA-256 mismatch for {directory}/{name}.", code="integrity")
        return data

    def verify(self) -> None:
        """Verify every state document and every media file the recording references."""
        seen: dict[tuple[str, str], int] = {}
        size = 0

        def new(directory: str, ref: BlobRef) -> bool:
            nonlocal size
            key = (directory, ref.sha256)
            if key in seen:
                if seen[key] != ref.size:
                    raise RecordingError(
                        "Conflicting sizes for a content-addressed file.", code="integrity"
                    )
                return False
            size += ref.size
            if size > self._limits.total_bytes:
                raise RecordingError(
                    "Recording states and media exceed the verification byte limit.",
                    code="limit_exceeded",
                )
            seen[key] = ref.size
            return True

        for media in extension_media(self._manifest.extensions):
            if new("media", media):
                self._read("media", media)
        by_state: dict[str, list[StateEntry]] = {}
        for entry in self._manifest.states:
            new("states", entry.state)
            by_state.setdefault(entry.state.sha256, []).append(entry)
        for entries in by_state.values():
            document = self._document(entries[0].state)
            for entry in entries:
                _check_values(entry, document)
            for media in document.media():
                if new("media", media):
                    self._read("media", media)


def _check_values(entry: StateEntry, document: RecordedState) -> None:
    if document.widgets is None:
        return
    values = document.widgets.values
    for name, control in document.controls.items():
        if control.object_id in values and canonical_json_bytes(
            values[control.object_id]
        ) != canonical_json_bytes(entry.inputs[name]):
            raise RecordingError(
                f"Recorded control {name!r} disagrees with the input vector.", code="integrity"
            )


def _check_outputs(document: RecordedState, selected: frozenset[str]) -> None:
    owners: dict[str, str | None] = {}
    for event in document.notebook:
        if event.kind != "execution":
            continue
        execution = event.data.get("execution")
        if not isinstance(execution, dict):
            raise RecordingError("A recorded execution must be an object.")
        execution_id = execution.get("id")
        owner = execution.get("cell_id", "")
        if (
            not isinstance(execution_id, str)
            or not execution_id
            or not (owner is None or (isinstance(owner, str) and owner))
        ):
            raise RecordingError("A recorded execution needs an id and a cell owner or null.")
        if execution_id in owners and owner != owners[execution_id]:
            raise RecordingError("A recorded execution names conflicting cell owners.")
        owners[execution_id] = owner
    for event in document.notebook:
        if event.kind in {"output", "console"}:
            item = event.data.get(event.kind)
            execution_id = item.get("execution_id") if isinstance(item, dict) else None
            if not isinstance(execution_id, str) or owners.get(execution_id) not in selected:
                raise RecordingError(f"A recorded {event.kind} must belong to a selected cell.")


def open_recording(
    path: str | os.PathLike[str], *, limits: RecordingLimits | None = None
) -> Recording:
    """Open `recording.json` in a local recording directory."""
    return Recording(path, limits=limits)
