"""Write content-addressed recording members in a private staging directory."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path

import msgspec

from marimo_export.recording._model import (
    BlobRef,
    Manifest,
    Media,
    RecordedState,
    RecordingError,
    RecordingLimits,
)
from marimo_export.wire import canonical_json_bytes


class RecordingWriter:
    def __init__(self, root: Path, limits: RecordingLimits):
        self.limits = limits
        self.root = root
        # Count the published closure: distinct states and the media they or the
        # manifest reference. Staged media without a reference is pruned.
        self._size = 0
        self._media: dict[str, int] = {}
        self._states: set[str] = set()
        self._referenced_media: set[str] = set()
        for directory in ("media", "states"):
            (root / directory).mkdir()

    def _put(self, directory: str, data: bytes, suffix: str = "") -> BlobRef:
        if not isinstance(data, bytes):
            raise TypeError("A recording member must be bytes.")
        if len(data) > self.limits.member_bytes:
            raise RecordingError(
                "The recording member exceeds the size limit.", code="limit_exceeded"
            )
        digest = hashlib.sha256(data).hexdigest()
        path = self.root / directory / (digest + suffix)
        if not path.exists():
            path.write_bytes(data)
        return BlobRef(digest, len(data))

    def _reference(self, digests: Iterable[str]) -> None:
        for digest in digests:
            if digest not in self._referenced_media:
                self._referenced_media.add(digest)
                self._size += self._media.get(digest, 0)
        if self._size > self.limits.total_bytes:
            raise RecordingError(
                "The recording exceeds the total byte limit.", code="limit_exceeded"
            )

    def add_media(
        self, data: bytes, mimetype: str, *, width: int | None = None, height: int | None = None
    ) -> Media:
        ref = self._put("media", data)
        self._media[ref.sha256] = ref.size
        return Media(ref.sha256, ref.size, mimetype, width, height)

    def add_state(self, state: RecordedState) -> BlobRef:
        ref = self._put("states", canonical_json_bytes(msgspec.to_builtins(state)), ".json")
        if ref.sha256 not in self._states:
            self._states.add(ref.sha256)
            self._size += ref.size
        self._reference(media.sha256 for media in state.media())
        return ref

    def write_manifest(self, manifest: Manifest) -> None:
        self._reference(
            ref.sha256
            for extension in manifest.extensions.values()
            for ref in extension.media.values()
        )
        for member in (self.root / "media").iterdir():
            if member.name not in self._referenced_media:
                member.unlink()
        data = canonical_json_bytes(msgspec.to_builtins(manifest))
        if len(data) > self.limits.manifest_bytes:
            raise RecordingError(
                "The recording manifest exceeds its size limit.", code="limit_exceeded"
            )
        (self.root / "recording.json").write_bytes(data)
