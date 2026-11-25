"""Scope export cache policy and activity to one exact graph."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal

from marimo_export._marimo.capabilities import CacheActivity
from marimo_export._marimo.compat.cache.store import CellAccess, CellTraffic

CacheDisposition = Literal["hit", "miss"]


@dataclass(slots=True)
class CacheLog:
    """Native cell-cache observations for one tracked graph."""

    output_cells: dict[Any, CacheDisposition] = field(default_factory=dict)
    authored_cells: dict[Any, CacheDisposition] = field(default_factory=dict)
    output_traffic: dict[Any, CellTraffic] = field(default_factory=dict)

    def activity(self) -> CacheActivity:
        return CacheActivity(
            authored_hits=sum(value == "hit" for value in self.authored_cells.values()),
            authored_misses=sum(value == "miss" for value in self.authored_cells.values()),
            projection_hits=sum(value == "hit" for value in self.output_cells.values()),
            projection_misses=sum(value == "miss" for value in self.output_cells.values()),
        )


@dataclass(slots=True)
class GraphScope:
    """Cache policy one owner applies to the cells of one graph."""

    graph: Any
    output_cells: frozenset[Any]
    log: CacheLog
    environment: str | None = None
    forced_cells: frozenset[Any] = frozenset()

    @property
    def block_name(self) -> str:
        """Native cache block for cells that share the producer environment."""

        return f"marimo_export_{self.environment}" if self.environment else "marimo_export"

    def lookup_access(self, cell_id: Any) -> CellAccess:
        """Return the store access for one cell's cache lookup."""

        with _SCOPES_LOCK:
            traffic = None
            if cell_id in self.output_cells:
                traffic = self.log.output_traffic[cell_id] = CellTraffic()
            return CellAccess(
                phase="lookup",
                miss=cell_id in self.forced_cells,
                traffic=traffic,
            )

    def save_access(self, cell_id: Any) -> CellAccess:
        """Return the store access for the entry one cell saves after it ran."""

        with _SCOPES_LOCK:
            return CellAccess(
                phase="save",
                traffic=self.log.output_traffic.get(cell_id),
            )

    def record(self, cell_id: Any, disposition: CacheDisposition) -> None:
        """Record whether marimo restored the cell or ran it."""

        with _SCOPES_LOCK:
            target = (
                self.log.output_cells if cell_id in self.output_cells else self.log.authored_cells
            )
            target[cell_id] = disposition


_SCOPES_LOCK = threading.RLock()
_SCOPES: dict[int, GraphScope] = {}


@contextmanager
def track_notebook_cache(
    child_graph: Any,
    output_cell_ids: frozenset[Any],
    *,
    environment: str | None = None,
) -> Iterator[CacheLog]:
    """Record effective cache decisions for one exact child graph."""

    scope = GraphScope(
        graph=child_graph,
        output_cells=output_cell_ids,
        log=CacheLog(),
        environment=environment,
    )
    key = id(child_graph)
    with _SCOPES_LOCK:
        if key in _SCOPES:
            raise RuntimeError("cache activity is already tracked for this graph")
        _SCOPES[key] = scope
    try:
        yield scope.log
    finally:
        with _SCOPES_LOCK:
            current = _SCOPES.get(key)
            if current is scope:
                del _SCOPES[key]


@contextmanager
def track_managed_parent_cache(graph: Any, *, environment: str | None = None) -> Iterator[None]:
    """Activate export cache policy for one owned parent graph."""

    with track_notebook_cache(graph, frozenset(), environment=environment):
        yield


@contextmanager
def force_cache_misses(graph: Any, cell_ids: frozenset[Any]) -> Iterator[None]:
    """Run selected cells live for one tracked graph.

    marimo saves each result under the cell's native key.
    """

    with _SCOPES_LOCK:
        scope = _require_scope(graph)
        if scope.forced_cells:
            raise RuntimeError("cache misses are already forced for this graph")
        scope.forced_cells = cell_ids
    try:
        yield
    finally:
        with _SCOPES_LOCK:
            current = _SCOPES.get(id(graph))
            if current is scope:
                current.forced_cells = frozenset()


def cache_scope(graph: Any) -> GraphScope | None:
    """Return the scope that owns this exact graph."""

    with _SCOPES_LOCK:
        scope = _SCOPES.get(id(graph))
        return scope if scope is not None and scope.graph is graph else None


def tracked_environment(graph: Any) -> str | None:
    """Return the dependency identity frozen by this graph's owner."""

    scope = cache_scope(graph)
    return None if scope is None else scope.environment


def _require_scope(graph: Any) -> GraphScope:
    scope = cache_scope(graph)
    if scope is None:
        raise RuntimeError("cache misses require an active graph scope")
    return scope


__all__ = [
    "CacheDisposition",
    "CacheLog",
    "GraphScope",
    "cache_scope",
    "force_cache_misses",
    "track_managed_parent_cache",
    "track_notebook_cache",
    "tracked_environment",
]
