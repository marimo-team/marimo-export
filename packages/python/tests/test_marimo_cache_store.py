from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace

import marimo._save.loaders.lazy as lazy_module
import numpy as np
import pytest
from marimo._save.cache import Cache, CacheState
from marimo._save.hash import HashKey
from marimo._save.stores.dict_store import DictStore
from marimo_export._marimo.capabilities import NativeNumpyReturn
from marimo_export._marimo.compat.cache.loader import SequentialLazyLoader
from marimo_export._marimo.compat.cache.receipts import read_cached_return
from marimo_export._marimo.compat.cache.scope import (
    cache_scope,
    force_cache_misses,
    track_notebook_cache,
)
from marimo_export._marimo.compat.cache.store import (
    CellAccess,
    CellTraffic,
    RecordingStore,
    cell_access,
)

_KEY = HashKey(hash="a" * 43, cache_type="Pure")
_MANIFEST_KEY = f"cell_cache/P_{'a' * 43}.jsonl"
_RETURN_KEY = f"cell_cache/{'a' * 43}/return.npy"


def _loader(backing: DictStore, name: str = "cell_cache") -> SequentialLazyLoader:
    return SequentialLazyLoader(
        name=name,
        store=RecordingStore(backing),
        signer=None,
        verification="off",
    )


def _save_array(loader: SequentialLazyLoader, access: CellAccess) -> None:
    with cell_access(CellAccess(phase="lookup")):
        attempt = loader.cache_attempt(set(), _KEY, set())
    attempt.update({}, meta={"return": np.arange(3), "runtime": 0.0})
    with cell_access(access):
        assert loader.save_cache(attempt)
    loader.flush()


def _lookup(loader: SequentialLazyLoader, access: CellAccess | None) -> Cache:
    with cell_access(access):
        return loader.cache_attempt(set(), _KEY, set())


def test_store_call_outside_cell_access_reaches_the_backing_store_unchanged() -> None:
    backing = DictStore()
    store = RecordingStore(backing)

    assert store.put("block/entry.jsonl", b"native")

    assert backing.get("block/entry.jsonl") == b"native"
    assert store.get("block/entry.jsonl") == b"native"
    assert store.hit("block/entry.jsonl")


def test_environment_blocks_keep_the_same_native_key_independent() -> None:
    backing = DictStore()
    first = _loader(backing, name="marimo_export_first")
    second = _loader(backing, name="marimo_export_second")

    _save_array(first, CellAccess(phase="save"))

    assert _lookup(first, None).hit
    assert not _lookup(second, None).hit


def test_saved_entry_is_recorded_under_the_key_its_lookup_read() -> None:
    loader = _loader(DictStore())
    traffic = CellTraffic()

    assert not _lookup(loader, CellAccess(phase="lookup", traffic=traffic)).hit
    assert traffic.manifest_key == _MANIFEST_KEY
    assert traffic.reads == {}

    _save_array(loader, CellAccess(phase="save", traffic=traffic))

    assert set(traffic.writes) == {_MANIFEST_KEY, _RETURN_KEY}
    saved = read_cached_return(
        traffic,
        "miss",
        output="array",
        value=None,
        python_type="numpy.ndarray",
    )
    assert isinstance(saved, NativeNumpyReturn)
    assert saved.payload == traffic.writes[_RETURN_KEY]


def test_restored_entry_is_recorded_from_the_bytes_the_loader_read() -> None:
    loader = _loader(DictStore())
    _save_array(loader, CellAccess(phase="save"))
    traffic = CellTraffic()

    assert _lookup(loader, CellAccess(phase="lookup", traffic=traffic)).hit

    assert set(traffic.reads) == {_MANIFEST_KEY, _RETURN_KEY}
    restored = read_cached_return(
        traffic,
        "hit",
        output="array",
        value=None,
        python_type="numpy.ndarray",
    )
    assert isinstance(restored, NativeNumpyReturn)
    assert np.array_equal(np.load(BytesIO(restored.payload)), np.arange(3))


def test_forced_miss_hides_a_stored_entry_and_keeps_its_native_key() -> None:
    backing = DictStore()
    loader = _loader(backing)
    _save_array(loader, CellAccess(phase="save"))
    stored = backing.get(_MANIFEST_KEY)
    traffic = CellTraffic()

    forced = _lookup(loader, CellAccess(phase="lookup", miss=True, traffic=traffic))

    assert not forced.hit
    assert traffic.manifest_key == _MANIFEST_KEY
    assert traffic.reads == {}
    assert backing.get(_MANIFEST_KEY) == stored
    assert _lookup(loader, CellAccess(phase="lookup")).hit


def test_graph_scope_selects_namespace_forced_cells_and_recorded_outputs() -> None:
    graph = object()

    with track_notebook_cache(graph, frozenset({"leaf"}), environment="first") as log:
        scope = cache_scope(graph)
        assert scope is not None
        authored = scope.lookup_access("authored")
        with force_cache_misses(graph, frozenset({"leaf"})):
            leaf = scope.lookup_access("leaf")
        saved = scope.save_access("leaf")

    with track_notebook_cache(graph, frozenset(), environment="second"):
        other = cache_scope(graph)
        assert other is not None

    assert scope.block_name != other.block_name
    assert (authored.miss, authored.traffic) == (False, None)
    assert leaf.miss
    assert leaf.traffic is log.output_traffic["leaf"]
    assert saved.traffic is leaf.traffic
    assert cache_scope(graph) is None


def test_scoped_loader_uses_the_sessions_configured_backing_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native = DictStore()
    context = SimpleNamespace(parent=None, cache=CacheState(store=native))
    monkeypatch.setattr(lazy_module, "safe_get_context", lambda: context)
    loader = SequentialLazyLoader(name="marimo_export_first", verification="off")

    _save_array(loader, CellAccess(phase="save"))

    assert native.hit(str(loader.build_path(_KEY)))
    assert _lookup(loader, None).hit
