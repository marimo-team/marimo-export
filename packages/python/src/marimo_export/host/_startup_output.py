"""Collect bounded diagnostics while the owned host is starting."""

from __future__ import annotations

from collections.abc import Iterable
from threading import Lock, Thread
from typing import IO

from marimo_export._diagnostics import safe_diagnostic

_MAX_BYTES = 8192


class StartupOutput:
    def __init__(self, stream: IO[bytes]) -> None:
        self._lock = Lock()
        self._data: bytearray | None = bytearray()
        self._truncated = False
        self._thread = Thread(target=self._drain, args=(stream,), daemon=True)
        self._thread.start()

    def _drain(self, stream: IO[bytes]) -> None:
        with stream:
            while chunk := stream.read(_MAX_BYTES):
                with self._lock:
                    if self._data is not None:
                        self._data.extend(chunk)
                        if len(self._data) > _MAX_BYTES:
                            del self._data[:-_MAX_BYTES]
                            self._truncated = True

    def diagnostic(self, secrets: Iterable[str], *, exited: bool) -> str:
        if exited:
            self._thread.join(timeout=0.5)
        with self._lock:
            data = bytes(self._data or b"")
            if self._truncated:
                # Redact complete lines so a clipped credential cannot escape matching.
                data = data.partition(b"\n")[2]
            if self._thread.is_alive():
                data = data.rpartition(b"\n")[0]
        return safe_diagnostic(
            data.decode("utf-8", errors="replace").strip(), secrets=secrets, maximum_chars=32768
        )[-4096:]

    def discard(self) -> None:
        with self._lock:
            self._data = None

    def join(self) -> None:
        self._thread.join(timeout=1)
