from __future__ import annotations

import hashlib
from typing import Literal

import msgspec
import pytest
from marimo._save.stubs.lazy_stub import Cache, CacheType, Item, Meta
from marimo_export import OutputSpec
from marimo_export._execution import PlannedOutput
from marimo_export._marimo.capabilities import (
    NativeArrowReturn,
    NativeBlobReturn,
    NativeNumpyReturn,
    NativeScalarReturn,
)
from marimo_export._marimo.compat.cache.receipts import read_cached_return
from marimo_export._marimo.compat.cache.store import CellTraffic
from marimo_export._marimo.compat.receipts import native_receipt
from marimo_export.descriptors import (
    ArrowDescriptor,
    BlobAssetDescriptor,
    NumpyDescriptor,
    ScalarDescriptor,
)
from marimo_export.errors import OutputError
from marimo_export.exporters import importable

_MANIFEST_KEY = "cell_cache/P_expected.jsonl"
_REFERENCE = "cell_cache/expected/return.npy"


def _manifest(return_value: Item | None, blob_hashes: dict[str, str] | None = None) -> bytes:
    return msgspec.json.encode(
        Cache(
            hash="expected",
            cache_type=CacheType.PURE,
            defs={},
            stateful_refs=[],
            meta=Meta(version=1, return_value=return_value, blob_hashes=blob_hashes or {}),
        )
    )


def _array_traffic(payload: bytes, *, digest_of: bytes | None = None) -> CellTraffic:
    recorded = {
        _MANIFEST_KEY: _manifest(
            Item(reference=_REFERENCE),
            {_REFERENCE: hashlib.sha256(digest_of or payload).hexdigest()},
        ),
        _REFERENCE: payload,
    }
    return CellTraffic(manifest_key=_MANIFEST_KEY, reads=dict(recorded), writes=dict(recorded))


def test_hit_receipt_uses_the_bytes_the_loader_read() -> None:
    traffic = _array_traffic(b"restored payload")
    traffic.writes = {}

    cached = read_cached_return(
        traffic,
        "hit",
        output="array",
        value=object(),
        python_type="builtins.object",
    )
    receipt = native_receipt(
        cached=cached,
        output="array",
        planned_output=PlannedOutput(
            name="array",
            source=OutputSpec.native("array").source,
            exporter=None,
        ),
        disposition="hit",
    )

    assert receipt.payload == b"restored payload"
    assert receipt.descriptor.provenance.to_value() == {"python_type": "builtins.object"}


def test_miss_receipt_uses_the_bytes_the_loader_wrote() -> None:
    traffic = _array_traffic(b"saved payload")
    traffic.reads = {_MANIFEST_KEY: _manifest(Item(primitive=1))}

    cached = read_cached_return(
        traffic,
        "miss",
        output="array",
        value=object(),
        python_type="numpy.ndarray",
    )

    assert isinstance(cached, NativeNumpyReturn)
    assert cached.payload == b"saved payload"


@pytest.mark.parametrize(
    ("item", "value", "python_type"),
    [
        (Item(primitive=1), 1, "builtins.int"),
        (Item(primitive=1.5), 1.5, "builtins.float"),
        (Item(primitive=True), True, "builtins.bool"),
        (Item(primitive="ready"), "ready", "builtins.str"),
        (Item(special_float="-inf"), float("-inf"), "builtins.float"),
        (Item(special_float="nan"), float("nan"), "builtins.float"),
        (Item(), None, "builtins.NoneType"),
        (None, None, "builtins.NoneType"),
    ],
)
def test_scalar_receipt_returns_the_inline_manifest_value(
    item: Item | None, value: object, python_type: str
) -> None:
    traffic = CellTraffic(manifest_key=_MANIFEST_KEY, reads={_MANIFEST_KEY: _manifest(item)})

    cached = read_cached_return(
        traffic, "hit", output="answer", value=value, python_type=python_type
    )

    assert isinstance(cached, NativeScalarReturn)
    assert cached.python_type == python_type
    assert repr(cached.value) == repr(value)


@pytest.mark.parametrize(
    ("item", "value", "python_type"),
    [
        (Item(primitive=1), 2, "builtins.int"),
        (Item(primitive=1), 1.0, "builtins.float"),
        (Item(primitive=1), True, "builtins.bool"),
        (Item(primitive=0.0), -0.0, "builtins.float"),
        (Item(module="math"), None, "builtins.NoneType"),
        (Item(unserializable_type="example.Value"), None, "builtins.NoneType"),
    ],
)
def test_scalar_receipt_rejects_a_live_value_that_differs_from_the_manifest(
    item: Item, value: object, python_type: str
) -> None:
    traffic = CellTraffic(manifest_key=_MANIFEST_KEY, reads={_MANIFEST_KEY: _manifest(item)})

    with pytest.raises(OutputError) as raised:
        read_cached_return(traffic, "hit", output="answer", value=value, python_type=python_type)

    assert raised.value.code == "cache_receipt_invalid"


def test_native_cache_return_variants_map_to_one_descriptor_shape() -> None:
    value_output = PlannedOutput(
        name="value",
        source=OutputSpec.native("value").source,
        exporter=None,
    )
    blob_exporter = importable("example:encode")
    blob_output = PlannedOutput(
        name="blob",
        source=OutputSpec.export("value", blob_exporter).source,
        exporter=blob_exporter,
    )

    scalar = native_receipt(
        cached=NativeScalarReturn(python_type="builtins.int", value=1),
        output="value",
        planned_output=value_output,
        disposition="hit",
    )
    numpy = native_receipt(
        cached=NativeNumpyReturn(python_type="numpy.ndarray", payload=b"numpy"),
        output="value",
        planned_output=value_output,
        disposition="hit",
    )
    arrow = native_receipt(
        cached=NativeArrowReturn(python_type="pyarrow.Table", payload=b"arrow"),
        output="value",
        planned_output=value_output,
        disposition="miss",
    )
    blob = native_receipt(
        cached=NativeBlobReturn(
            python_type="marimo_export.outputs.BlobAsset",
            envelope=b"envelope",
            data=b"payload",
            media_type="application/octet-stream",
            filename="value.bin",
            metadata={"kind": "example"},
        ),
        output="blob",
        planned_output=blob_output,
        disposition="miss",
    )

    assert isinstance(scalar.descriptor, ScalarDescriptor)
    assert scalar.payload is None
    assert isinstance(numpy.descriptor, NumpyDescriptor)
    assert numpy.payload == b"numpy"
    assert isinstance(arrow.descriptor, ArrowDescriptor)
    assert arrow.payload == b"arrow"
    assert isinstance(blob.descriptor, BlobAssetDescriptor)
    assert blob.payload == b"envelope"


@pytest.mark.parametrize("disposition", ["hit", "miss"])
def test_receipt_rejects_a_blob_that_differs_from_its_manifest_digest(
    disposition: Literal["hit", "miss"],
) -> None:
    traffic = _array_traffic(b"substituted array bytes", digest_of=b"signed array bytes")

    with pytest.raises(OutputError) as raised:
        read_cached_return(
            traffic,
            disposition,
            output="array",
            value=object(),
            python_type="numpy.ndarray",
        )

    assert raised.value.code == "cache_receipt_invalid"


def test_receipt_reports_an_entry_the_run_never_saved() -> None:
    restored = _array_traffic(b"array bytes")
    restored.writes = {}
    without_lookup = CellTraffic()
    without_blob = _array_traffic(b"array bytes")
    del without_blob.reads[_REFERENCE]

    cases: tuple[tuple[CellTraffic, Literal["hit", "miss"]], ...] = (
        (restored, "miss"),
        (without_lookup, "hit"),
        (without_blob, "hit"),
    )
    for traffic, disposition in cases:
        with pytest.raises(OutputError) as raised:
            read_cached_return(
                traffic,
                disposition,
                output="array",
                value=object(),
                python_type="numpy.ndarray",
            )
        assert raised.value.code == "cache_receipt_missing"


@pytest.mark.parametrize("encoded", [b"not json", b"[]", b'{"hash": "expected"}', b'{"meta": {}}'])
def test_receipt_rejects_a_manifest_it_cannot_read(encoded: bytes) -> None:
    traffic = CellTraffic(manifest_key=_MANIFEST_KEY, reads={_MANIFEST_KEY: encoded})

    with pytest.raises(OutputError) as raised:
        read_cached_return(traffic, "hit", output="answer", value=None, python_type="x")

    assert raised.value.code == "cache_receipt_invalid"
