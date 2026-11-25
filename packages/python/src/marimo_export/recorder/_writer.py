"""Write content-addressed recording members in a private staging directory."""

from __future__ import annotations

import hashlib
from pathlib import Path

import msgspec

from marimo_export.recording import (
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
        self._size = 0
        self._referenced_media: set[str] = set()
        for directory in ("media", "states"):
            (root / directory).mkdir()

    def _put(self, directory: str, data: bytes, suffix: str = "") -> BlobRef:
        if not isinstance(data, bytes):
            raise TypeError("A recording member must be bytes.")
        if len(data) > self.limits.member_bytes:
            raise RecordingError("The recording member exceeds the size limit.")
        digest = hashlib.sha256(data).hexdigest()
        path = self.root / directory / (digest + suffix)
        if not path.exists():
            if self._size + len(data) > self.limits.total_bytes:
                raise RecordingError("The recording exceeds the total byte limit.")
            path.write_bytes(data)
            self._size += len(data)
        return BlobRef(digest, len(data))

    def add_media(
        self, data: bytes, mimetype: str, *, width: int | None = None, height: int | None = None
    ) -> Media:
        ref = self._put("media", data)
        return Media(ref.sha256, ref.size, mimetype, width, height)

    def add_state(self, state: RecordedState) -> BlobRef:
        self._referenced_media.update(ref.sha256 for ref in state.media())
        return self._put("states", canonical_json_bytes(msgspec.to_builtins(state)), ".json")

    def write_manifest(self, manifest: Manifest) -> None:
        for extension in manifest.extensions.values():
            self._referenced_media.update(ref.sha256 for ref in extension.media.values())
        for member in (self.root / "media").iterdir():
            if member.name not in self._referenced_media:
                member.unlink()
        data = canonical_json_bytes(msgspec.to_builtins(manifest))
        if len(data) > self.limits.manifest_bytes:
            raise RecordingError("The recording manifest exceeds its size limit.")
        (self.root / "recording.json").write_bytes(data)
