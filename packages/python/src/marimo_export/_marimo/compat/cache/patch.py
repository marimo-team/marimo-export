"""Own reversible process-global Marimo cache patches."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager, nullcontext
from typing import Any, cast

from marimo_export.errors import CompatibilityError

_PROCESS_PATCH_LOCK = threading.RLock()


class _CloseHandle:
    def __init__(self, callback: Callable[[], None]) -> None:
        self._callback = callback
        self._lock = threading.Lock()
        self._closed = False

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            try:
                self._callback()
            finally:
                self._closed = True


class _CachePatchCoordinator:
    """Reference-count one coherent replacement of Marimo cache globals."""

    def __init__(self) -> None:
        self._lock = _PROCESS_PATCH_LOCK
        self._tokens: set[object] = set()
        self._original_lifecycle: Any = None
        self._lifecycle: Any = None

    def open(self) -> _CloseHandle:
        import marimo._runtime.executor.lifecycles.cached as cached_lifecycle

        token = object()
        with self._lock:
            if self._tokens:
                self._require_installed(cached_lifecycle)
            else:
                from marimo_export._marimo.compat.cache.lifecycle import ScopedCachedLifecycle

                self._original_lifecycle = cached_lifecycle.CachedLifecycle
                self._lifecycle = ScopedCachedLifecycle
                cast(Any, cached_lifecycle).CachedLifecycle = self._lifecycle
            self._tokens.add(token)
        return _CloseHandle(lambda: self._release(token))

    def _release(self, token: object) -> None:
        import marimo._runtime.executor.lifecycles.cached as cached_lifecycle

        with self._lock:
            self._tokens.remove(token)
            try:
                self._require_installed(cached_lifecycle)
                if not self._tokens:
                    cast(Any, cached_lifecycle).CachedLifecycle = self._original_lifecycle
            finally:
                if not self._tokens:
                    self._original_lifecycle = self._lifecycle = None

    def _require_installed(self, cached_lifecycle: Any) -> None:
        if cached_lifecycle.CachedLifecycle is not self._lifecycle:
            raise CompatibilityError(
                "another owner replaced Marimo's cache integration during export",
                code="marimo_cache_patch_conflict",
            )

    def native_lifecycle(self) -> Any:
        import marimo._runtime.executor.lifecycles.cached as cached_lifecycle

        with self._lock:
            if self._tokens:
                self._require_installed(cached_lifecycle)
                return self._original_lifecycle
            return getattr(cached_lifecycle, "CachedLifecycle", None)


_PATCHES = _CachePatchCoordinator()
_BORROWED_RUN_LOCK = threading.Lock()


@asynccontextmanager
async def borrowed_cache_compat() -> AsyncIterator[None]:
    """Own the cache patch while one borrowed child runs."""

    while not _BORROWED_RUN_LOCK.acquire(blocking=False):
        await asyncio.sleep(0.001)
    handle: _CloseHandle | None = None
    try:
        handle = _PATCHES.open()
        yield
    finally:
        try:
            if handle is not None:
                handle.close()
        finally:
            _BORROWED_RUN_LOCK.release()


@contextmanager
def managed_cache_compat(
    hooks: Any,
    parent_graph: Any | None = None,
    *,
    environment: str | None = None,
) -> Iterator[None]:
    """Own the cache patch for one owned kernel lifespan."""

    from marimo_export._marimo.compat.cache.barrier import add_cache_write_barrier
    from marimo_export._marimo.compat.cache.scope import track_managed_parent_cache

    scope = (
        nullcontext()
        if parent_graph is None
        else track_managed_parent_cache(parent_graph, environment=environment)
    )
    with scope:
        handle = _PATCHES.open()
        try:
            add_cache_write_barrier(hooks)
            yield
        finally:
            handle.close()


def native_cache_lifecycle() -> Any:
    """Return marimo's lifecycle class while the scoped adapter is installed."""

    return _PATCHES.native_lifecycle()


__all__ = ["borrowed_cache_compat", "managed_cache_compat", "native_cache_lifecycle"]
