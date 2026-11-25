"""Apply export cache policy to each cell of an owned graph."""

from __future__ import annotations

import time
from typing import Any

from marimo._runtime.exceptions import MarimoRuntimeException
from marimo._runtime.executor.lifecycles import Skip
from marimo._runtime.executor.lifecycles.cached import CachedLifecycle
from marimo._save.cache import Cache
from marimo._save.stubs.lazy_stub import UnhashableStub
from marimo._save.stubs.ui_element_stub import UIElementStub

from marimo_export._marimo.compat.cache.loader import SequentialLazyLoader
from marimo_export._marimo.compat.cache.scope import cache_scope
from marimo_export._marimo.compat.cache.store import cell_access


class ScopedCachedLifecycle(CachedLifecycle):
    """Route an owned cell's cache bytes and rerun a hit that cannot serve the session.

    A graph without a scope keeps marimo's native lifecycle.
    """

    def __init__(self, graph: Any, pin_modules: bool = True, loader: Any = "lazy") -> None:
        super().__init__(graph, pin_modules=pin_modules, loader=loader)
        scope = cache_scope(graph)
        if scope is not None:
            self._loader = SequentialLazyLoader(name=scope.block_name)

    def setup(self, cell: Any, glbls: Any) -> Any:
        scope = cache_scope(self._graph)
        if scope is None:
            return super().setup(cell, glbls)
        cell_id = cell.cell_id
        try:
            with cell_access(scope.lookup_access(cell_id)):
                decision = super().setup(cell, glbls)
        except Exception as error:
            # Marimo records an exception that escapes a lifecycle as an
            # untyped error. A runtime exception keeps the exception on the
            # cell, so export failures name its type.
            raise MarimoRuntimeException from error
        if not isinstance(decision, Skip):
            scope.record(cell_id, "miss")
            return decision
        attempt = self._attempts.get(cell_id)
        if attempt is not None:
            retry = (
                _empty_attempt(attempt)
                if _restored_session_state(attempt, glbls)
                else _rerun_unavailable_attempt(attempt)
            )
            if retry is not attempt:
                self._attempts[cell_id] = retry
                self._exec_starts[cell_id] = time.time()
                scope.record(cell_id, "miss")
                return None
        scope.record(cell_id, "hit")
        return decision

    def teardown(self, cell: Any, glbls: Any, run_result: Any) -> None:
        scope = cache_scope(self._graph)
        if scope is None:
            super().teardown(cell, glbls, run_result)
            return
        with cell_access(scope.save_access(cell.cell_id)):
            super().teardown(cell, glbls, run_result)


def _restored_session_state(attempt: Any, glbls: Any) -> bool:
    from marimo._runtime.state import State

    return any(
        isinstance(glbls.get(name), State)
        for name in attempt.defs
        if name not in attempt.stateful_refs
    )


def _rerun_unavailable_attempt(attempt: Cache) -> Cache:
    if not attempt.hit or not (
        any(_contains_unavailable(value) for value in attempt.defs.values())
        or _contains_unavailable(attempt.meta.get("return"))
    ):
        return attempt
    return _empty_attempt(attempt)


def _contains_unavailable(value: object, seen: set[int] | None = None) -> bool:
    if isinstance(value, (UIElementStub, UnhashableStub)):
        return True
    if not isinstance(value, (dict, list, set, tuple)):
        return False
    if seen is None:
        seen = set()
    identity = id(value)
    if identity in seen:
        return False
    seen.add(identity)
    values = value.values() if isinstance(value, dict) else value
    return any(_contains_unavailable(item, seen) for item in values)


def _empty_attempt(attempt: Cache) -> Cache:
    return Cache.empty(
        key=attempt.key,
        defs=set(attempt.defs),
        stateful_refs=set(attempt.stateful_refs),
    )


__all__ = ["ScopedCachedLifecycle"]
