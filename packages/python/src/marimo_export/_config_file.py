"""Strict JSON and YAML authoring files for recording configuration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, cast

import yaml
from yaml.events import AliasEvent
from yaml.nodes import MappingNode, Node
from yaml.resolver import BaseResolver

from marimo_export._diagnostics import safe_diagnostic
from marimo_export._json import decode_json_object
from marimo_export.errors import SpecError

_MAX_CONFIG_BYTES = 16 * 1024 * 1024
_MAX_YAML_DEPTH = 256
_MAX_YAML_NODES = 100_000
_MAX_ERROR_MESSAGE_CHARS = 2048


def load_config(path: str | os.PathLike[str], *, label: str) -> object:
    """Read a bounded UTF-8 JSON or YAML configuration document."""
    source = Path(path)
    try:
        with source.open("rb") as stream:
            data = stream.read(_MAX_CONFIG_BYTES + 1)
    except (OSError, ValueError) as error:
        raise SpecError(safe_diagnostic(f"could not read {label} {source}: ", error)) from error
    if len(data) > _MAX_CONFIG_BYTES:
        raise SpecError(f"{label} exceeds {_MAX_CONFIG_BYTES} bytes: {source}")
    if source.suffix.lower() in {".yaml", ".yml"}:
        return decode_yaml(data, source=str(source), label=label)
    if source.suffix.lower() == ".json":
        try:
            return decode_json_object(data, f"{label} {source}")
        except (TypeError, ValueError) as error:
            raise SpecError(safe_diagnostic(error)) from error
    raise SpecError(f"{label} path must end in .json, .yaml, or .yml: {source}")


def decode_yaml(data: str | bytes, *, source: str, label: str) -> object:
    """Parse a UTF-8 YAML document with bounded depth and node count."""
    if not isinstance(data, (str, bytes)):
        raise TypeError("text must be a string or bytes")
    try:
        encoded = data.encode("utf-8") if isinstance(data, str) else data
        if len(encoded) > _MAX_CONFIG_BYTES:
            raise SpecError(f"{label} exceeds {_MAX_CONFIG_BYTES} bytes: {source}")
        loader = _ConfigLoader(encoded.decode("utf-8"), label)
        try:
            return loader.get_single_data()
        finally:
            loader.dispose()
    except UnicodeError as error:
        raise SpecError(f"{label} must be UTF-8: {source}") from error
    except RecursionError as error:
        raise SpecError(f"{label} YAML exceeds {_MAX_YAML_DEPTH} container levels") from error
    except (yaml.YAMLError, ValueError, OverflowError) as error:
        problem = getattr(error, "problem", None) or str(error)
        raise SpecError(safe_diagnostic(f"invalid YAML in {label} {source}: ", problem)) from error


class _ConfigLoader(yaml.SafeLoader):
    def __init__(self, stream: str, label: str) -> None:
        super().__init__(stream)
        self.label = label
        self._composition_depth = 0
        self._composition_nodes = 0

    def compose_node(self, parent: Node | None, index: Any) -> Node:
        if self.check_event(AliasEvent):
            raise SpecError(
                f"{self.label} YAML aliases are invalid",
                code="spec_invalid",
            )
        self._composition_depth += 1
        self._composition_nodes += 1
        try:
            if self._composition_depth > _MAX_YAML_DEPTH:
                raise SpecError(
                    f"{self.label} YAML exceeds {_MAX_YAML_DEPTH} container levels",
                    code="spec_invalid",
                )
            if self._composition_nodes > _MAX_YAML_NODES:
                raise SpecError(
                    f"{self.label} YAML exceeds {_MAX_YAML_NODES} nodes",
                    code="spec_invalid",
                )
            return cast(Node, super().compose_node(parent, index))
        finally:
            self._composition_depth -= 1


def _construct_unique_mapping(
    loader: _ConfigLoader,
    node: MappingNode,
    deep: bool = False,
) -> dict[object, object]:
    result: dict[object, object] = {}
    for key_node, value_node in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            raise SpecError(
                f"{loader.label} YAML merge keys are invalid",
                code="spec_invalid",
            )
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in result
        except TypeError as error:
            raise SpecError(
                f"{loader.label} object keys must be scalar values",
                code="spec_invalid",
            ) from error
        if duplicate:
            raise SpecError(
                safe_diagnostic(
                    f"{loader.label} contains duplicate key ",
                    repr(key),
                    maximum_chars=_MAX_ERROR_MESSAGE_CHARS,
                ),
                code="spec_invalid",
            )
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


_ConfigLoader.add_constructor(BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)
