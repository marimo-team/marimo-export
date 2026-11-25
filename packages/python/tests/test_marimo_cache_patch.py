from __future__ import annotations

from contextlib import ExitStack
from types import SimpleNamespace
from typing import Any, cast

import pytest
from marimo._runtime.executor.lifecycles import Skip
from marimo._runtime.executor.lifecycles import cached as cached_lifecycle
from marimo._runtime.executor.lifecycles.cached import CachedLifecycle
from marimo._runtime.runner.hooks import NotebookCellHooks
from marimo._runtime.runner.result import RunResult
from marimo._runtime.state import State
from marimo._save.cache import Cache
from marimo._save.loaders import PERSISTENT_LOADERS
from marimo._save.stubs.lazy_stub import UnhashableStub
from marimo_export._marimo.compat.cache.lifecycle import (
    ScopedCachedLifecycle,
)
from marimo_export._marimo.compat.cache.patch import _PATCHES, managed_cache_compat
from marimo_export._marimo.compat.cache.probe import require_cache_capabilities
from marimo_export._marimo.compat.cache.scope import (
    force_cache_misses,
    track_managed_parent_cache,
    track_notebook_cache,
)
from marimo_export._marimo.compat.cache.store import (
    CellAccess,
    cell_access,
    current_cell_access,
)
from marimo_export.errors import CompatibilityError


def test_overlapping_managed_cache_leases_restore_after_the_last_close() -> None:
    original_loader = PERSISTENT_LOADERS["lazy"]
    original_lifecycle = cached_lifecycle.CachedLifecycle
    hooks = NotebookCellHooks()
    with ExitStack() as first, ExitStack() as second:
        first.enter_context(managed_cache_compat(hooks))
        second.enter_context(managed_cache_compat(hooks))
        first.close()
        assert PERSISTENT_LOADERS["lazy"] is original_loader
        assert cached_lifecycle.CachedLifecycle is ScopedCachedLifecycle
        require_cache_capabilities()

    assert PERSISTENT_LOADERS["lazy"] is original_loader
    assert cached_lifecycle.CachedLifecycle is original_lifecycle


def test_patch_conflict_releases_ownership_and_restores_owned_globals() -> None:
    original_loader = PERSISTENT_LOADERS["lazy"]
    original_lifecycle = cached_lifecycle.CachedLifecycle
    handle = _PATCHES.open()
    installed_lifecycle = cached_lifecycle.CachedLifecycle

    class ForeignLifecycle(CachedLifecycle):
        pass

    cast(Any, cached_lifecycle).CachedLifecycle = ForeignLifecycle

    try:
        with pytest.raises(CompatibilityError, match="another owner"):
            handle.close()

        assert PERSISTENT_LOADERS["lazy"] is original_loader
        assert cached_lifecycle.CachedLifecycle is ForeignLifecycle
    finally:
        if PERSISTENT_LOADERS["lazy"] is not original_loader:
            cast(Any, cached_lifecycle).CachedLifecycle = installed_lifecycle
            handle.close()
        cast(Any, cached_lifecycle).CachedLifecycle = original_lifecycle


def test_complete_lifecycle_leaves_untracked_unavailable_hits_native(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = object()
    attempt = Cache(
        defs={"value": UnhashableStub(var_name="value", error_msg="unavailable")},
        hash="a" * 64,
        cache_type="Pure",
        stateful_refs=set(),
        hit=True,
        meta={},
    )
    decision = Skip(result=RunResult(output=None, exception=None))
    lifecycle = cast(Any, object.__new__(ScopedCachedLifecycle))
    lifecycle._graph = graph
    lifecycle._attempts = {"cell": attempt}
    lifecycle._exec_starts = {}
    monkeypatch.setattr(CachedLifecycle, "setup", lambda self, cell, glbls: decision)

    observed = lifecycle.setup(SimpleNamespace(cell_id="cell"), {})

    assert observed is decision
    assert lifecycle._attempts["cell"] is attempt


def test_complete_lifecycle_leaves_untracked_setup_failures_native(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lifecycle = cast(Any, object.__new__(ScopedCachedLifecycle))
    lifecycle._graph = object()

    def fail(self: Any, cell: Any, glbls: Any) -> None:
        raise TypeError("unhashable")

    monkeypatch.setattr(CachedLifecycle, "setup", fail)

    with pytest.raises(TypeError, match="unhashable"):
        lifecycle.setup(SimpleNamespace(cell_id="cell"), {})


def _restored_lifecycle(graph: object, attempt: Cache) -> Any:
    lifecycle = cast(Any, object.__new__(ScopedCachedLifecycle))
    lifecycle._graph = graph
    lifecycle._attempts = {"cell": attempt}
    lifecycle._exec_starts = {}
    return lifecycle


def _hit(defs: dict[str, object]) -> Cache:
    return Cache(
        defs=defs,
        hash="a" * 64,
        cache_type="Pure",
        stateful_refs=set(),
        hit=True,
        meta={},
    )


def _restore(monkeypatch: pytest.MonkeyPatch) -> Skip:
    decision = Skip(result=RunResult(output=None, exception=None))
    monkeypatch.setattr(CachedLifecycle, "setup", lambda self, cell, glbls: decision)
    return decision


def test_recreated_session_state_counts_as_an_authored_miss(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = object()
    state = State(1)
    lifecycle = _restored_lifecycle(graph, _hit({"get_selected": state}))
    _restore(monkeypatch)

    with track_notebook_cache(graph, frozenset()) as log:
        decision = lifecycle.setup(SimpleNamespace(cell_id="cell"), {"get_selected": state})

    assert decision is None
    assert not lifecycle._attempts["cell"].hit
    assert log.activity().authored_hits == 0
    assert log.activity().authored_misses == 1


def test_restored_cell_counts_as_a_hit_for_its_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    graph = object()
    lifecycle = _restored_lifecycle(graph, _hit({"value": 1}))
    decision = _restore(monkeypatch)

    with track_notebook_cache(graph, frozenset({"leaf"})) as log:
        assert lifecycle.setup(SimpleNamespace(cell_id="cell"), {}) is decision
        lifecycle._attempts["leaf"] = _hit({})
        assert lifecycle.setup(SimpleNamespace(cell_id="leaf"), {}) is decision

    activity = log.activity()
    assert (activity.authored_hits, activity.authored_misses) == (1, 0)
    assert (activity.projection_hits, activity.projection_misses) == (1, 0)


def test_lifecycle_applies_the_scope_access_to_lookup_and_save(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = object()
    lifecycle = _restored_lifecycle(graph, _hit({}))
    observed: list[CellAccess | None] = []
    monkeypatch.setattr(
        CachedLifecycle,
        "setup",
        lambda self, cell, glbls: observed.append(current_cell_access()),
    )
    monkeypatch.setattr(
        CachedLifecycle,
        "teardown",
        lambda self, cell, glbls, result: observed.append(current_cell_access()),
    )
    leaf = SimpleNamespace(cell_id="leaf")

    with (
        track_notebook_cache(graph, frozenset({"leaf"}), environment="first") as log,
        force_cache_misses(graph, frozenset({"leaf"})),
    ):
        lifecycle.setup(leaf, {})
        lifecycle.teardown(leaf, {}, RunResult(output=None, exception=None))
    with cell_access(None):
        lifecycle.setup(leaf, {})

    lookup, save, untracked = observed
    assert lookup is not None and save is not None
    assert (lookup.phase, lookup.miss) == ("lookup", True)
    assert (save.phase, save.miss) == ("save", False)
    assert lookup.traffic is save.traffic is log.output_traffic["leaf"]
    assert untracked is None
    assert log.activity().projection_misses == 1


def test_complete_lifecycle_reruns_unavailable_hits_in_managed_parent_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = object()
    attempt = Cache(
        defs={"value": UnhashableStub(var_name="value", error_msg="unavailable")},
        hash="a" * 64,
        cache_type="Pure",
        stateful_refs=set(),
        hit=True,
        meta={},
    )
    decision = Skip(result=RunResult(output=None, exception=None))
    lifecycle = cast(Any, object.__new__(ScopedCachedLifecycle))
    lifecycle._graph = graph
    lifecycle._attempts = {"cell": attempt}
    lifecycle._exec_starts = {}
    monkeypatch.setattr(CachedLifecycle, "setup", lambda self, cell, glbls: decision)

    with track_managed_parent_cache(graph):
        observed = lifecycle.setup(SimpleNamespace(cell_id="cell"), {})

    assert observed is None
    assert not lifecycle._attempts["cell"].hit
