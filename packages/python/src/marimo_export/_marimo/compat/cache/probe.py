"""Validate the pinned private Marimo cache contract."""

from __future__ import annotations

import hashlib
import inspect
import json
from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files
from typing import Any

import msgspec

from marimo_export.errors import CompatibilityError

_RELEASE = json.loads(
    files("marimo_export._marimo.compat").joinpath("release.json").read_text(encoding="utf-8")
)
MARIMO_VERSION: str = _RELEASE["version"]
MARIMO_RELEASE_COMMIT: str = _RELEASE["commit"]
_SOURCE_SHA256: dict[str, str] = _RELEASE["cache_source_sha256"]
_POLARS_LOADERS: dict[str, str] = _RELEASE["polars_lazy_stub_loaders"]
_RECEIPT_FIELDS: dict[str, list[str]] = _RELEASE["receipt_schema_fields"]


def require_cache_capabilities() -> None:
    """Validate the private kernel and cache surfaces used during preparation."""

    try:
        observed_version = version("marimo")
    except PackageNotFoundError as error:
        raise CompatibilityError(
            "install marimo and marimo-export[producer] in the notebook environment",
            code="marimo_incompatible",
        ) from error
    if observed_version != MARIMO_VERSION:
        raise CompatibilityError(
            f"marimo-export requires Marimo {MARIMO_VERSION}, observed {observed_version}",
            code="marimo_incompatible",
            details={"expected": MARIMO_VERSION, "observed": observed_version},
        )

    try:
        import cryptography
    except ImportError as error:
        raise CompatibilityError(
            "marimo-export cached execution requires cryptography",
            code="marimo_incompatible",
        ) from error
    if not getattr(cryptography, "__version__", None):
        raise CompatibilityError(
            "marimo-export cached execution requires cryptography",
            code="marimo_incompatible",
        )

    try:
        import marimo._save.hash as hash_module
        import marimo._save.loaders.lazy as lazy_module
        import marimo._save.stubs as stubs_module
        import marimo._save.stubs.lazy_stub as schema_module
    except ImportError as error:
        _raise_drift(["cache_modules"], cause=error)

    from marimo_export._marimo.compat.cache.host import native_host_cache_contract
    from marimo_export._marimo.compat.cache.patch import native_cache_lifecycle

    lifecycle = native_cache_lifecycle()
    restored_ui_defs, tensor_buffer, polars_loaders = native_host_cache_contract()
    lazy_loader = getattr(lazy_module, "LazyLoader", None)
    lazy_store = getattr(lazy_module, "LazyStore", None)
    flush_active_caches = getattr(lazy_module, "flush_active_caches", None)
    cache_signature_error = getattr(lazy_module, "CacheSignatureError", None)
    cache_schema = getattr(schema_module, "Cache", None)
    meta_schema = getattr(schema_module, "Meta", None)
    item_schema = getattr(schema_module, "Item", None)
    blob_schema = getattr(stubs_module, "BlobAsset", None)

    symbols = {
        "CachedLifecycle.__init__": getattr(lifecycle, "__init__", None),
        "CachedLifecycle._restored_ui_defs": restored_ui_defs,
        "CachedLifecycle.setup": getattr(lifecycle, "setup", None),
        "BlobAsset.schema_source": blob_schema,
        "CacheSignatureError": cache_signature_error,
        "LazyLoader.__init__": getattr(lazy_loader, "__init__", None),
        "LazyLoader._dispatch_write": getattr(lazy_loader, "_dispatch_write", None),
        "LazyLoader._read_blobs": getattr(lazy_loader, "_read_blobs", None),
        "LazyLoader.load_cache": getattr(lazy_loader, "load_cache", None),
        "LazyStore": lazy_store,
        "encode._contiguous_tensor_bytes": tensor_buffer,
        "flush_active_caches": flush_active_caches,
        "hash_module": getattr(hash_module, "hash_module", None),
    }
    drift = [
        name
        for name, symbol in symbols.items()
        if _SOURCE_SHA256.get(name) != _source_digest(symbol)
    ]
    if polars_loaders != _POLARS_LOADERS:
        drift.append("LAZY_STUB_LOOKUP.polars")
    if not isinstance(cache_signature_error, type):
        drift.append("CacheSignatureError")
    for name, schema in (
        ("BlobAsset", blob_schema),
        ("Cache", cache_schema),
        ("Item", item_schema),
        ("Meta", meta_schema),
    ):
        if _schema_fields(schema) != tuple(_RECEIPT_FIELDS[name]):
            drift.append(f"{name}.schema")
    if drift:
        _raise_drift(drift)


def _source_digest(symbol: Any) -> str | None:
    try:
        source = inspect.getsource(symbol)
    except (OSError, TypeError):
        return None
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _schema_fields(schema: Any) -> tuple[str, ...]:
    try:
        return tuple(field.name for field in msgspec.structs.fields(schema))
    except (TypeError, ValueError):
        return ()


def _raise_drift(symbols: list[str], *, cause: BaseException | None = None) -> None:
    error = CompatibilityError(
        "the installed Marimo cache implementation differs from the supported release",
        code="marimo_incompatible",
        details={"capability": "cached_state_execution", "symbols": sorted(set(symbols))},
    )
    if cause is not None:
        raise error from cause
    raise error


__all__ = ["MARIMO_RELEASE_COMMIT", "MARIMO_VERSION", "require_cache_capabilities"]
