from __future__ import annotations

import keyword
from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

from marimo_export._json import JsonObject, JsonValue, portable_json_object
from marimo_export._limits import MAX_NAME_BYTES
from marimo_export.values import Size, _scale, normalize_accept


@dataclass(frozen=True, slots=True)
class ExporterDefinition:
    module: str
    symbol: str
    distributions: tuple[str, ...] = ()
    # Capture binds a custom exporter's callable through a registry token.
    custom: bool = False
    # A live exporter's leaf skips native cache restoration and reruns in every
    # state run. Custom callables can read state outside their declared source,
    # and the AnyWidget bundle captures the widget model of the current session.
    live: bool = False


_BUILTINS = {
    "altair.png": ExporterDefinition(
        module="marimo_export.exporters._runtime.altair",
        symbol="png",
        distributions=("altair", "vl-convert-python"),
    ),
    "altair.vegalite": ExporterDefinition(
        module="marimo_export.exporters._runtime.altair",
        symbol="vegalite",
        distributions=("altair",),
    ),
    "anywidget.bundle": ExporterDefinition(
        module="marimo_export.exporters._runtime.anywidget",
        symbol="bundle",
        distributions=("anywidget",),
        live=True,
    ),
    "blob.html": ExporterDefinition(
        module="marimo_export.exporters._runtime.blob",
        symbol="html",
    ),
    "blob.json": ExporterDefinition(
        module="marimo_export.exporters._runtime.blob",
        symbol="json",
    ),
    "blob.text": ExporterDefinition(
        module="marimo_export.exporters._runtime.blob",
        symbol="text",
    ),
    "media": ExporterDefinition(
        module="marimo_export.exporters._runtime.media",
        symbol="media",
        distributions=("altair", "matplotlib", "vl-convert-python"),
    ),
    "parquet.table": ExporterDefinition(
        module="marimo_export.exporters._runtime.parquet",
        symbol="table",
        distributions=("pyarrow",),
    ),
}
BUILTIN_DISTRIBUTIONS = frozenset(
    name for definition in _BUILTINS.values() for name in definition.distributions
)
_COMPRESSIONS = frozenset({"snappy", "none", "gzip", "brotli", "lz4", "zstd"})
_MAX_CUSTOM_DEPENDENCIES = 256


def normalize_exporter(
    name: object,
    options: object,
    dependencies: object,
) -> tuple[str, JsonObject, tuple[str, ...]]:
    if not isinstance(name, str) or not name:
        raise TypeError("exporter name must be a non-empty string")
    parsed = portable_json_object(options, f"exporter {name!r} options")
    parsed_dependencies = _normalize_dependencies(dependencies)
    if name in _BUILTINS:
        if parsed_dependencies:
            raise ValueError(f"built-in exporter {name!r} does not accept dependencies")
        return name, _normalize_builtin_options(name, parsed), ()
    _parse_import_reference(name)
    for option in parsed:
        if not option.isidentifier() or keyword.iskeyword(option):
            raise ValueError(
                f"custom exporter option {option!r} must be a non-keyword Python identifier"
            )
    return name, parsed, parsed_dependencies


def runtime_reference(name: str) -> ExporterDefinition:
    definition = _BUILTINS.get(name)
    if definition is not None:
        return definition
    module, symbol = _parse_import_reference(name)
    return ExporterDefinition(module=module, symbol=symbol, custom=True, live=True)


def _size_option(size: JsonValue) -> JsonObject:
    if not isinstance(size, dict) or not set(size) <= {"width", "height"}:
        raise TypeError("media option 'size' must be an object with a width, a height, or both")
    checked = Size(
        cast("float | None", size.get("width")), cast("float | None", size.get("height"))
    )
    return {"width": checked.width, "height": checked.height}


def _normalize_builtin_options(name: str, options: JsonObject) -> JsonObject:
    if name in {"altair.vegalite", "anywidget.bundle"}:
        _exact_options(name, options, set())
        return {}
    if name == "altair.png":
        _exact_options(name, options, {"scale"})
        return {"scale": _scale(options.get("scale", 1.0))}
    if name == "media":
        _exact_options(name, options, {"accept", "scale", "size"})
        accept = options.get("accept")
        if not isinstance(accept, list):
            raise TypeError("media option 'accept' must be an array of media types")
        normalized: JsonObject = {
            "accept": list(normalize_accept(cast(list[str], accept))),
            "scale": _scale(options.get("scale", 1.0)),
        }
        if (size := options.get("size")) is not None:
            normalized["size"] = _size_option(size)
        return normalized
    if name == "parquet.table":
        _exact_options(name, options, {"compression", "filename"})
        compression = options.get("compression", "snappy")
        if not isinstance(compression, str) or compression not in _COMPRESSIONS:
            raise ValueError(
                "parquet.table option 'compression' must be one of: "
                "brotli, gzip, lz4, none, snappy, zstd"
            )
        result: JsonObject = {"compression": compression}
        if "filename" in options:
            result["filename"] = _optional_filename(options["filename"], name)
        return result
    if name == "blob.json":
        return _blob_options(
            name,
            options,
            default_media_type="application/json",
            accepts_media_type=True,
        )
    if name == "blob.text":
        return _blob_options(
            name,
            options,
            default_media_type="text/plain; charset=utf-8",
            accepts_media_type=True,
        )
    if name == "blob.html":
        return _blob_options(
            name,
            options,
            default_media_type=None,
            accepts_media_type=False,
        )
    raise AssertionError(f"unhandled built-in exporter {name!r}")


def _blob_options(
    name: str,
    options: JsonObject,
    *,
    default_media_type: str | None,
    accepts_media_type: bool,
) -> JsonObject:
    accepted = {"filename", "metadata"}
    if accepts_media_type:
        accepted.add("media_type")
    _exact_options(name, options, accepted)
    result: JsonObject = {}
    if default_media_type is not None:
        media_type = options.get("media_type", default_media_type)
        if not isinstance(media_type, str) or not media_type.strip():
            raise TypeError(f"{name} option 'media_type' must be a non-empty string")
        result["media_type"] = media_type
    if "filename" in options:
        result["filename"] = _optional_filename(options["filename"], name)
    if "metadata" in options:
        metadata = options["metadata"]
        if not isinstance(metadata, dict):
            raise TypeError(f"{name} option 'metadata' must be an object")
        result["metadata"] = metadata
    return result


def _optional_filename(value: JsonValue, name: str) -> JsonValue:
    if value is not None and (not isinstance(value, str) or not value):
        raise TypeError(f"{name} option 'filename' must be a non-empty string or null")
    return value


def _exact_options(name: str, options: Mapping[str, JsonValue], accepted: set[str]) -> None:
    unexpected = sorted(set(options) - accepted)
    if unexpected:
        raise ValueError(f"{name} does not accept option {unexpected[0]!r}")


def _parse_import_reference(value: str) -> tuple[str, str]:
    if value.count(":") != 1:
        raise ValueError(f"unknown exporter {value!r}; custom exporters use 'module:symbol'")
    module, symbol = value.split(":", maxsplit=1)
    if not is_module_name(module) or not symbol.isidentifier() or keyword.iskeyword(symbol):
        raise ValueError(f"custom exporter {value!r} must name an importable symbol")
    return module, symbol


def _normalize_dependencies(value: object) -> tuple[str, ...]:
    if not isinstance(value, tuple):
        raise TypeError("custom exporter dependencies must be a tuple of module names")
    dependencies = value
    if len(dependencies) > _MAX_CUSTOM_DEPENDENCIES:
        raise ValueError(
            f"custom exporter dependencies must contain at most {_MAX_CUSTOM_DEPENDENCIES} modules"
        )
    for dependency in dependencies:
        if not isinstance(dependency, str) or not is_module_name(dependency):
            raise ValueError(
                f"custom exporter dependency {dependency!r} must name an importable module"
            )
    if dependencies != tuple(sorted(set(dependencies))):
        raise ValueError("custom exporter dependencies must be sorted and unique")
    return cast(tuple[str, ...], dependencies)


def is_module_name(value: str) -> bool:
    """Return whether ``value`` is a dotted module name within the name byte limit."""

    return (
        bool(value)
        and len(value.encode("utf-8")) <= MAX_NAME_BYTES
        and all(part.isidentifier() and not keyword.iskeyword(part) for part in value.split("."))
    )


__all__ = ["BUILTIN_DISTRIBUTIONS", "ExporterDefinition", "normalize_exporter", "runtime_reference"]
