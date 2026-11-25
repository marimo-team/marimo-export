"""Record and route cell-cache bytes through marimo's cache store."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Literal

from marimo._save.loaders.lazy import LazyStore


@dataclass(slots=True)
class CellTraffic:
    """Native cache bytes one cell read and wrote in one run.

    `manifest_key` is the first key the cell's lookup read. marimo writes the
    manifest under the same key after a live run.
    """

    manifest_key: str | None = None
    reads: dict[str, bytes] = field(default_factory=dict)
    writes: dict[str, bytes] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CellAccess:
    """Cache policy for the store calls one cell makes in one phase.

    `miss` answers every read as absent, so
    marimo runs the cell and saves its result under the native key. `traffic`
    collects the bytes of a cell whose entry becomes an export output.
    """

    phase: Literal["lookup", "save"]
    miss: bool = False
    traffic: CellTraffic | None = None


_ACCESS: ContextVar[CellAccess | None] = ContextVar("marimo_export_cell_cache_access", default=None)
_TRAFFIC_LOCK = threading.Lock()


@contextmanager
def cell_access(access: CellAccess | None) -> Iterator[None]:
    """Apply `access` to the store calls made inside the block."""

    token = _ACCESS.set(access)
    try:
        yield
    finally:
        _ACCESS.reset(token)


def current_cell_access() -> CellAccess | None:
    """Return the access that applies to a store call made now."""

    return _ACCESS.get()


def run_with_cell_access(function: Callable[[], None]) -> Callable[[], None]:
    """Bind the calling cell's access to a function that runs on another thread."""

    access = current_cell_access()

    def bound() -> None:
        with cell_access(access):
            function()

    return bound


class RecordingStore(LazyStore):
    """Observe the selected cell's native cache reads and writes."""

    def get(self, key: str) -> bytes | None:
        access = current_cell_access()
        if access is None:
            return super().get(key)
        _note_lookup(access, key)
        if access.miss and access.phase == "lookup":
            return None
        value = super().get(key)
        if value is not None and access.traffic is not None:
            with _TRAFFIC_LOCK:
                access.traffic.reads[key] = value
        return value

    def hit(self, key: str) -> bool:
        access = current_cell_access()
        if access is None:
            return super().hit(key)
        _note_lookup(access, key)
        if access.miss and access.phase == "lookup":
            return False
        return super().hit(key)

    def put(self, key: str, value: bytes) -> bool:
        access = current_cell_access()
        if access is None:
            return super().put(key, value)
        stored = super().put(key, value)
        if stored and access.traffic is not None:
            with _TRAFFIC_LOCK:
                access.traffic.writes[key] = bytes(value)
        return stored

    def clear(self, key: str) -> bool:
        access = current_cell_access()
        if access is None:
            return super().clear(key)
        if access.traffic is not None:
            with _TRAFFIC_LOCK:
                access.traffic.reads.pop(key, None)
                access.traffic.writes.pop(key, None)
        return super().clear(key)


def _note_lookup(access: CellAccess, key: str) -> None:
    traffic = access.traffic
    if traffic is None or access.phase != "lookup":
        return
    with _TRAFFIC_LOCK:
        if traffic.manifest_key is None:
            traffic.manifest_key = key


__all__ = [
    "CellAccess",
    "CellTraffic",
    "RecordingStore",
    "cell_access",
    "current_cell_access",
    "run_with_cell_access",
]
