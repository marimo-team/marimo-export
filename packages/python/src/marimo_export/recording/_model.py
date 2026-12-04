"""Wire records for notebook recording v1."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated, Any, Literal, TypeAlias, TypeVar

import msgspec

from marimo_export._json import decode_json
from marimo_export.errors import MarimoExportError
from marimo_export.wire import canonical_json_bytes

MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_MEMBER_BYTES = 64 * 1024 * 1024
MAX_CLOSURE_BYTES = 512 * 1024 * 1024

_Name = Annotated[str, msgspec.Meta(min_length=1)]
_Integer = Annotated[int, msgspec.Meta(ge=0, le=2**53 - 1)]
_TOKEN = r"[a-z0-9][a-z0-9!#$&^_.+-]{0,126}"
_MIME = re.compile(f"{_TOKEN}/{_TOKEN}")
_NAMESPACE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*(?:\.[a-z][a-z0-9]*(?:-[a-z0-9]+)*)+")
_DIGEST = re.compile(r"[a-f0-9]{64}")
_LANGUAGE = re.compile(r"[a-z][a-z0-9_+-]{0,31}")
_BAD_FILE_CHAR = re.compile(r"[\x00-\x1f\x7f:#?%\\]")


@dataclass(frozen=True, slots=True, kw_only=True)
class RecordingLimits:
    """Byte budgets for opening the manifest, reading a member, and verifying the closure."""

    manifest_bytes: int = MAX_MANIFEST_BYTES
    member_bytes: int = MAX_MEMBER_BYTES
    total_bytes: int = MAX_CLOSURE_BYTES

    def __post_init__(self) -> None:
        for name in ("manifest_bytes", "member_bytes", "total_bytes"):
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value <= 2**53 - 1:
                raise ValueError(f"{name} must be a nonnegative safe integer.")


RecordingErrorCode: TypeAlias = Literal[
    "not_found", "integrity", "limit_exceeded", "invalid_format", "read_problem", "not_acceptable"
]


@dataclass(frozen=True, slots=True)
class ReadProblem:
    """The host's structured answer that a state recorded instead of a value."""

    type: str
    title: str
    status: int
    detail: str | None = None


class RecordingError(MarimoExportError):
    """A recording is missing, corrupt, too large, malformed, or lacks a selection.

    `code` names the failure: `not_found` for a missing recording or selection,
    `integrity` for bytes that disagree with their reference, `limit_exceeded`
    for a byte budget, `invalid_format` for a document outside the format,
    `read_problem` for a read that the state recorded as a host problem, and
    `not_acceptable` for a read whose recorded answer matches none of the
    requested media types. `problem` holds the recorded problem, or the 406
    problem of a refused request, and `available` lists the accept entries
    the read can answer.
    """

    code: RecordingErrorCode  # ty: ignore[incompatible-mutable-override]  # pyrefly: ignore[bad-override-mutable-attribute]

    def __init__(
        self,
        message: str,
        *,
        code: RecordingErrorCode = "invalid_format",
        problem: ReadProblem | None = None,
        available: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message, code=code)
        self.problem = problem
        self.available = available


class _Record(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    pass


class BlobRef(_Record, frozen=True):
    sha256: str
    size: _Integer

    def __post_init__(self) -> None:
        if _DIGEST.fullmatch(self.sha256) is None:
            raise RecordingError("Expected a lowercase SHA-256 digest.")


class Media(BlobRef, frozen=True):
    mimetype: str
    width: _Integer | None = None
    height: _Integer | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if _MIME.fullmatch(self.mimetype) is None:
            raise RecordingError("Expected a concrete lowercase media type.")


class EventRecord(_Record, frozen=True):
    kind: _Name
    data: dict[str, Any]
    id: str | None


class SourceRecord(_Record, frozen=True):
    language: str
    sha256: str

    def __post_init__(self) -> None:
        if _LANGUAGE.fullmatch(self.language) is None:
            raise RecordingError("Expected a lowercase source language name.")
        if _DIGEST.fullmatch(self.sha256) is None:
            raise RecordingError("Expected a lowercase SHA-256 digest.")


class ProvenanceRecord(_Record, frozen=True):
    notebook_id: _Name
    source: str | None
    document_etag: str | None
    rules: tuple[SourceRecord, ...]


class Extension(_Record, frozen=True):
    data: Any
    media: dict[_Name, Media]


class RevisionRecord(_Record, frozen=True):
    execution_id: _Name
    update: _Integer


class _ReadRecord(_Record, frozen=True, kw_only=True):
    variable: _Name
    variable_id: _Name
    pointer: str
    transform: SourceRecord | msgspec.UnsetType = msgspec.UNSET
    accept: tuple[str, ...]
    revision: RevisionRecord

    def __post_init__(self) -> None:
        if self.pointer and (
            not self.pointer.startswith("/")
            or re.search(r"~(?![01])", self.pointer)
            or self.pointer.count("/") > 64
            or len(self.pointer.encode("utf-8")) > 4096
        ):
            raise RecordingError(
                "Expected a valid JSON Pointer of at most 64 tokens and 4096 bytes."
            )
        if (
            len(self.accept) > 32
            or len(set(self.accept)) != len(self.accept)
            or any(mime != "*/*" and _MIME.fullmatch(mime) is None for mime in self.accept)
        ):
            raise RecordingError("Expected up to 32 distinct accepted media types.")


class RecordedRead(_ReadRecord, frozen=True, kw_only=True):
    accepted: str
    media: Media

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.accepted not in (self.accept or ("*/*",)):
            raise RecordingError("The accepted entry must be one of the read's accept list.")
        if self.accepted != "*/*" and self.media.mimetype != self.accepted:
            raise RecordingError("Data media must have the media type of its accepted entry.")


class ReadProblemRecord(_Record, frozen=True, omit_defaults=True):
    type: _Name
    title: _Name
    status: Literal[404, 406, 413]
    detail: str | msgspec.UnsetType = msgspec.UNSET


class RecordedReadProblem(_ReadRecord, frozen=True, kw_only=True):
    problem: ReadProblemRecord


class ControlRecord(_Record, frozen=True):
    object_id: _Name
    domain: dict[str, Any] | None


class WidgetRecord(_Record, frozen=True):
    runtime_id: _Name
    values: dict[str, Any]
    models: tuple[Any, ...]


class StateEntry(_Record, frozen=True):
    names: tuple[_Name, ...]
    inputs: dict[_Name, Any]
    state: BlobRef


class Manifest(_Record, frozen=True):
    version: Literal[1]
    provenance: ProvenanceRecord
    catalog: tuple[EventRecord, ...]
    inputs: dict[_Name, Literal["ordinary", "control"]]
    outputs: Literal["all"] | tuple[_Name, ...]
    states: tuple[StateEntry, ...]
    default: _Name
    extensions: dict[str, Extension]

    def __post_init__(self) -> None:
        _snapshot(self.catalog)
        if self.outputs != "all" and len(set(self.outputs)) != len(self.outputs):
            raise RecordingError("Selected output cell IDs must be distinct.")
        _namespaces(self.extensions)
        names: set[str] = set()
        vectors: set[bytes] = set()
        for entry in self.states:
            if not entry.names:
                raise RecordingError("Each state needs at least one name.")
            for name in entry.names:
                if name in names:
                    raise RecordingError(f"Duplicate state name {name!r}.")
                names.add(name)
            if entry.inputs.keys() != self.inputs.keys():
                raise RecordingError("Each state must assign every declared input.")
            vector = canonical_json_bytes(entry.inputs)
            if vector in vectors:
                raise RecordingError("State input vectors must be distinct.")
            vectors.add(vector)
        if self.default not in names:
            raise RecordingError("The default must name a recorded state.")


class RecordedState(_Record, frozen=True, omit_defaults=True):
    notebook: tuple[EventRecord, ...]
    controls: dict[_Name, ControlRecord]
    widgets: WidgetRecord | None
    reads: dict[_Name, RecordedRead]
    files: dict[str, Media]
    extensions: dict[str, Extension]
    read_problems: dict[_Name, RecordedReadProblem] = msgspec.field(default_factory=dict)

    def __post_init__(self) -> None:
        _snapshot(self.notebook)
        if self.reads.keys() & self.read_problems.keys():
            raise RecordingError("A read name must have one recorded answer.")
        _namespaces(self.extensions)
        if len({control.object_id for control in self.controls.values()}) != len(self.controls):
            raise RecordingError("Control object IDs must be distinct within a state.")
        for path in self.files:
            if _BAD_FILE_CHAR.search(path) or any(
                part in {"", ".", ".."} for part in path.split("/")
            ):
                raise RecordingError("Expected a relative logical file path.")

    def media(self) -> Iterator[Media]:
        """Yield every read, file, and extension media reference in the state."""
        yield from (read.media for read in self.reads.values())
        yield from self.files.values()
        yield from extension_media(self.extensions)


def extension_media(extensions: dict[str, Extension]) -> Iterator[Media]:
    for extension in extensions.values():
        yield from extension.media.values()


def _snapshot(events: tuple[EventRecord, ...]) -> None:
    if (
        not events
        or events[-1].kind != "ready"
        or any(event.kind in {"reset", "ready"} for event in events[:-1])
    ):
        raise RecordingError("A snapshot must end at its first ready event and contain no reset.")


def _namespaces(extensions: dict[str, Extension]) -> None:
    for namespace in extensions:
        if _NAMESPACE.fullmatch(namespace) is None:
            raise RecordingError("Expected a dot-qualified extension namespace.")


_T = TypeVar("_T", Manifest, RecordedState)


def decode_document(data: bytes, model: type[_T], label: str) -> _T:
    try:
        # Portable JSON preserves the browser's numeric identity, including
        # integer-valued decimal and exponent spellings in integer fields.
        encoded = canonical_json_bytes(decode_json(data, label))
        return msgspec.json.decode(encoded, type=model)
    except (ValueError, msgspec.DecodeError) as error:
        raise RecordingError(f"Invalid {label}: {error}") from error
