"""Read and verify a finite-state notebook recording on disk."""

from __future__ import annotations

import copy
import hashlib
import os
import stat
from collections.abc import Mapping
from pathlib import Path

from marimo_export._secure_io import SecureReadError, read_relative_file
from marimo_export.wire import canonical_json_bytes

from ._model import (
    BlobRef,
    Manifest,
    Media,
    RecordedState,
    RecordingError,
    RecordingLimits,
    StateEntry,
    decode_document,
    extension_media,
)


class Recording:
    """A manifest with lazy, digest-checked reads of its states and media."""

    def __init__(
        self, path: str | os.PathLike[str], *, limits: RecordingLimits | None = None
    ) -> None:
        if limits is not None and not isinstance(limits, RecordingLimits):
            raise TypeError("Expected RecordingLimits or None.")
        self._limits = limits if limits is not None else RecordingLimits()
        root = Path(path).expanduser().absolute()
        try:
            info = root.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise RecordingError("The recording root must be a regular directory.")
            self._root = root.parent.resolve(strict=True) / root.name
            data = read_relative_file(
                self._root, ("recording.json",), max_bytes=self._limits.manifest_bytes
            )
        except OSError as error:
            raise RecordingError(f"Cannot open recording.json: {error}") from error
        self._manifest = decode_document(data, Manifest, "recording.json")
        outputs = self._manifest.outputs
        self._outputs = None if outputs == "all" else frozenset(outputs)
        self._by_name = {alias: entry for entry in self._manifest.states for alias in entry.names}
        self._by_inputs = {
            canonical_json_bytes(entry.inputs): entry for entry in self._manifest.states
        }
        self._control_names = {
            name for name, kind in self._manifest.inputs.items() if kind == "control"
        }

    @property
    def path(self) -> Path:
        return self._root

    @property
    def manifest(self) -> Manifest:
        """Return a detached copy of the manifest read at open."""
        return copy.deepcopy(self._manifest)

    @property
    def default_state(self) -> RecordedState:
        return self.state(self._manifest.default)

    def state(self, name: str) -> RecordedState:
        """Read the state identified by an alias. Raise KeyError for an unknown alias."""
        return self._state(self._by_name[name])

    def resolve(self, inputs: Mapping[str, object]) -> RecordedState:
        """Read the state for a complete input vector. Raise KeyError when absent."""
        if not isinstance(inputs, Mapping):
            raise TypeError("Expected a mapping of input names to values.")
        key = canonical_json_bytes(inputs)
        entry = self._by_inputs.get(key)
        if entry is None:
            raise KeyError("No state matches the supplied input vector.")
        return self._state(entry)

    def _state(self, entry: StateEntry) -> RecordedState:
        state = self._read_state(entry.state)
        self._check_values(entry, state)
        return state

    def _read_state(self, ref: BlobRef) -> RecordedState:
        label = f"{ref.sha256}.json"
        state = decode_document(self._read("states", label, ref), RecordedState, label)
        if state.controls.keys() != self._control_names:
            raise RecordingError("State controls must match the manifest's control inputs.")
        if self._outputs is not None:
            _check_outputs(state, self._outputs)
        return state

    @staticmethod
    def _check_values(entry: StateEntry, state: RecordedState) -> None:
        if state.widgets is None:
            return
        values = state.widgets.values
        for name, control in state.controls.items():
            if control.object_id in values and canonical_json_bytes(
                values[control.object_id]
            ) != canonical_json_bytes(entry.inputs[name]):
                raise RecordingError(f"Recorded control {name!r} disagrees with the input vector.")

    def media(self, media: Media) -> bytes:
        """Read bytes at the media reference and verify their size and SHA-256 digest."""
        if not isinstance(media, Media):
            raise TypeError("Expected a Media reference.")
        return self._read("media", media.sha256, media)

    def _read(self, directory: str, name: str, ref: BlobRef) -> bytes:
        try:
            data = read_relative_file(
                self._root,
                (directory, name),
                expected_size=ref.size,
                max_bytes=self._limits.member_bytes,
            )
        except SecureReadError as error:
            raise RecordingError(f"Cannot read {directory}/{name}: {error}") from error
        if hashlib.sha256(data).hexdigest() != ref.sha256:
            raise RecordingError(f"SHA-256 mismatch for {directory}/{name}.")
        return data

    def verify(self) -> None:
        """Verify all states and every media file referenced by the recording."""
        seen: dict[tuple[str, str], int] = {}
        size = 0

        def new(directory: str, ref: BlobRef) -> bool:
            nonlocal size
            key = (directory, ref.sha256)
            if key in seen:
                if seen[key] != ref.size:
                    raise RecordingError("Conflicting sizes for a content-addressed file.")
                return False
            size += ref.size
            if size > self._limits.total_bytes:
                raise RecordingError(
                    "Recording states and media exceed the verification byte limit."
                )
            seen[key] = ref.size
            return True

        for media in extension_media(self._manifest.extensions):
            if new("media", media):
                self.media(media)
        by_state: dict[str, list[StateEntry]] = {}
        for entry in self._manifest.states:
            new("states", entry.state)
            by_state.setdefault(entry.state.sha256, []).append(entry)
        for entries in by_state.values():
            state = self._read_state(entries[0].state)
            for entry in entries:
                self._check_values(entry, state)
            for media in state.media():
                if new("media", media):
                    self.media(media)


def _check_outputs(state: RecordedState, selected: frozenset[str]) -> None:
    owners: dict[str, str | None] = {}
    for event in state.notebook:
        if event.kind != "execution":
            continue
        execution = event.data.get("execution")
        if not isinstance(execution, dict):
            continue
        execution_id = execution.get("id")
        if not isinstance(execution_id, str) or not execution_id:
            continue
        cell = execution.get("cell_id")
        owner = cell if isinstance(cell, str) else None
        if execution_id in owners and owner != owners[execution_id]:
            raise RecordingError("A recorded execution names conflicting cell owners.")
        owners[execution_id] = owner
    for event in state.notebook:
        if event.kind in {"output", "console"}:
            item = event.data.get(event.kind)
            execution_id = item.get("execution_id") if isinstance(item, dict) else None
            if not isinstance(execution_id, str) or owners.get(execution_id) not in selected:
                raise RecordingError(f"A recorded {event.kind} must belong to a selected cell.")


def open_recording(
    path: str | os.PathLike[str], *, limits: RecordingLimits | None = None
) -> Recording:
    """Open recording.json in a local recording directory."""
    return Recording(path, limits=limits)
