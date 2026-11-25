"""Read one output's return value from the native cache bytes of its run."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any, cast

import msgspec

from marimo_export._json import json_object
from marimo_export._marimo.capabilities import (
    NativeArrowReturn,
    NativeBlobReturn,
    NativeCacheReturn,
    NativeNumpyReturn,
    NativeScalarReturn,
    UnavailableOutputError,
)
from marimo_export._marimo.compat.cache.barrier import flush_native_caches
from marimo_export._marimo.compat.cache.scope import CacheDisposition
from marimo_export._marimo.compat.cache.store import CellTraffic
from marimo_export.descriptors import ScalarValue
from marimo_export.errors import CodecError, OutputError

_SPECIAL_FLOATS = {"nan": math.nan, "inf": math.inf, "-inf": -math.inf}
_INLINE_ITEM_FIELDS = frozenset({"primitive", "special_float", "hash", "type_hint"})


def read_cached_return(
    traffic: CellTraffic,
    disposition: CacheDisposition,
    *,
    output: str,
    value: object,
    python_type: str,
    native_value: bool = False,
) -> NativeCacheReturn:
    """Decode the entry marimo restored or saved for one output cell.

    A hit reads the bytes marimo's loader accepted when it restored the cell.
    A miss reads the bytes the loader wrote after the cell ran. Each blob is
    checked against the digest its manifest records.
    """

    from marimo._save.stubs import BlobAsset as NativeBlobAsset

    flush_native_caches()
    recorded = traffic.reads if disposition == "hit" else traffic.writes
    encoded = None if traffic.manifest_key is None else recorded.get(traffic.manifest_key)
    if not encoded:
        raise OutputError(
            f"output {output!r} has no native cache receipt",
            code="cache_receipt_missing",
            details={"output": output},
        )
    manifest = _manifest(encoded, output)
    returned = manifest["meta"].get("return_value")
    reference = None if returned is None else returned.get("reference")
    if reference is None:
        manifest_value = _inline_value(returned, output)
        manifest_type = _python_type(manifest_value)
        if (
            not _is_scalar(manifest_value)
            or not _same_scalar(manifest_value, value)
            or manifest_type != python_type
        ):
            raise OutputError(
                f"output {output!r} live scalar differs from its native cache receipt",
                code="cache_receipt_invalid",
                details={"output": output},
            )
        return NativeScalarReturn(
            python_type=manifest_type,
            value=cast(ScalarValue, manifest_value),
        )

    payload = recorded.get(reference) if isinstance(reference, str) else None
    if payload is None:
        raise OutputError(
            f"output {output!r} native return asset is missing",
            code="cache_receipt_missing",
            details={"output": output},
        )
    expected = manifest["meta"].get("blob_hashes", {}).get(reference)
    if expected is not None and expected != hashlib.sha256(payload).hexdigest():
        raise OutputError(
            f"output {output!r} native return asset differs from its manifest digest",
            code="cache_receipt_invalid",
            details={"output": output},
        )

    suffix = PurePosixPath(reference).suffix
    if suffix == ".npy":
        return NativeNumpyReturn(
            python_type=python_type,
            payload=payload,
        )
    if suffix == ".arrow":
        return NativeArrowReturn(
            python_type=python_type,
            payload=payload,
        )
    if native_value and suffix in {".pickle", ".pt"}:
        message = f"{python_type} has no portable native representation."
        raise UnavailableOutputError(
            f"output {output!r}: {message}",
            reason="representation_unavailable",
            reason_message=message,
            details={"output": output, "codec": suffix[1:]},
        )
    if suffix != ".bin":
        raise CodecError(
            f"output {output!r} uses unsupported native cache codec {suffix or '<inline>'!r}",
            code="codec_invalid",
            details={"output": output},
        )
    try:
        blob = msgspec.msgpack.decode(payload, type=NativeBlobAsset)
    except msgspec.DecodeError as error:
        raise CodecError(
            f"output {output!r} has an invalid BlobAsset envelope",
            code="codec_invalid",
            details={"output": output},
        ) from error
    if blob.media_type is None:
        raise CodecError(
            f"output {output!r} BlobAsset has no media type",
            code="codec_invalid",
            details={"output": output},
        )
    try:
        metadata = json_object(blob.metadata, f"output {output!r} BlobAsset metadata")
    except (TypeError, ValueError) as error:
        raise CodecError(
            f"output {output!r} BlobAsset metadata is not portable",
            code="codec_invalid",
            details={"output": output},
        ) from error
    return NativeBlobReturn(
        python_type=python_type,
        envelope=payload,
        data=blob.data,
        media_type=blob.media_type,
        filename=blob.filename,
        metadata=metadata,
    )


def _manifest(encoded: bytes, output: str) -> Mapping[str, Any]:
    """Parse the manifest fields a return receipt reads.

    The manifest is marimo's lazy cache entry: a JSON object whose `meta`
    holds the `return_value` item and, for a signed entry, `blob_hashes`.
    """

    try:
        manifest = json.loads(encoded)
    except ValueError as error:
        raise _invalid_manifest(output) from error
    if not isinstance(manifest, dict):
        raise _invalid_manifest(output)
    meta = manifest.get("meta")
    if not isinstance(manifest.get("hash"), str) or not isinstance(meta, dict):
        raise _invalid_manifest(output)
    returned = meta.get("return_value")
    hashes = meta.get("blob_hashes", {})
    if (returned is not None and not isinstance(returned, dict)) or not isinstance(hashes, dict):
        raise _invalid_manifest(output)
    return manifest


def _invalid_manifest(output: str) -> OutputError:
    return OutputError(
        f"output {output!r} has an invalid native cache manifest",
        code="cache_receipt_invalid",
        details={"output": output},
    )


def _inline_value(returned: Mapping[str, Any] | None, output: str) -> object:
    """Return the scalar a manifest item holds inline.

    An item that holds a module, function, class, import, or unserializable
    marker is not a scalar return.
    """

    if returned is None:
        return None
    if not set(returned) <= _INLINE_ITEM_FIELDS:
        raise OutputError(
            f"output {output!r} native cache receipt holds no scalar or asset",
            code="cache_receipt_invalid",
            details={"output": output},
        )
    special = returned.get("special_float")
    if special is not None:
        if special not in _SPECIAL_FLOATS:
            raise _invalid_manifest(output)
        return _SPECIAL_FLOATS[special]
    return returned.get("primitive")


def _python_type(value: object) -> str:
    return f"{type(value).__module__}.{type(value).__qualname__}"


def _is_scalar(value: object) -> bool:
    return value is None or isinstance(value, (bool, str, int, float))


def _same_scalar(left: object, right: object) -> bool:
    if type(left) is not type(right):
        return False
    if isinstance(left, float) and isinstance(right, float):
        if math.isnan(left) or math.isnan(right):
            return math.isnan(left) and math.isnan(right)
        if left == 0 and right == 0:
            return math.copysign(1, left) == math.copysign(1, right)
    return left == right


__all__ = ["read_cached_return"]
