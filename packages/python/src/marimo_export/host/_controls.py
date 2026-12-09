"""Notebook input controls and the frontend widget state of a runtime."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Annotated

import msgspec

from marimo_export._json import JsonObject, JsonValue, canonical_bytes, json_object, json_value

from ._connection import HostError
from ._values import Revision


@dataclass(frozen=True, slots=True)
class WidgetState:
    """A runtime's frontend control values and open model notifications."""

    runtime_id: str
    values: JsonObject
    models: tuple[JsonValue, ...]

    @classmethod
    def from_record(cls, data: JsonObject) -> WidgetState:
        """Validate a `{runtime_id, values, models}` widget record."""
        runtime = data.get("runtime_id")
        models = data.get("models")
        if not isinstance(runtime, str) or not runtime or not isinstance(models, list):
            raise HostError("invalid-response", "The host returned an invalid widget snapshot.")
        return cls(runtime, json_object(data["values"]), tuple(json_value(m) for m in models))


@dataclass(frozen=True, slots=True)
class Control:
    """A named variable's rendered UI control and its frontend value domain."""

    name: str
    object_id: str
    plugin: str
    initial: JsonValue
    domain: JsonObject | None
    variable_id: str
    revision: Revision

    def accepts(self, value: JsonValue) -> bool:
        domain = self.domain
        if domain is None:
            return True
        if domain["kind"] == "options":
            choices = domain["values"]
            assert isinstance(choices, list)
            return any(canonical_bytes(value) == canonical_bytes(v) for v in choices)
        if not numeric(value):
            return False
        start, stop, step = domain["start"], domain["stop"], domain["step"]
        assert isinstance(start, (int, float)) and isinstance(stop, (int, float))
        assert isinstance(step, (int, float)) and isinstance(value, (int, float))
        if not start <= value <= stop:
            return False
        position = (value - start) / step
        return math.isclose(position, round(position), abs_tol=1e-6, rel_tol=0)


def numeric(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class _SetValues(msgspec.Struct, tag="set_values", tag_field="kind", forbid_unknown_fields=True):
    values: dict[str, object]


class _Invoke(msgspec.Struct, tag="invoke", tag_field="kind", forbid_unknown_fields=True):
    namespace: str
    name: str
    args: object


class _Update(msgspec.Struct, tag="update", tag_field="kind", forbid_unknown_fields=True):
    state: dict[str, object]
    buffer_paths: list[list[str | Annotated[int, msgspec.Meta(ge=0)]]]


class _Custom(msgspec.Struct, tag="custom", tag_field="kind", forbid_unknown_fields=True):
    content: object


class _Model(msgspec.Struct, tag="model", tag_field="kind", forbid_unknown_fields=True):
    model_id: Annotated[str, msgspec.Meta(min_length=1)]
    message: _Update | _Custom
    buffers: list[bytes]


def validate_widget_request(request: JsonObject) -> None:
    """Raise `invalid-request` unless the request is a set_values, invoke, or model write."""
    try:
        data = msgspec.json.decode(msgspec.json.encode(request), type=_SetValues | _Invoke | _Model)
    except msgspec.ValidationError as error:
        raise HostError("invalid-request", "The widget request has invalid fields.") from error
    if (
        isinstance(data, _Model)
        and isinstance(data.message, _Update)
        and len(data.message.buffer_paths) != len(data.buffers)
    ):
        raise HostError("invalid-request", "Each widget buffer needs one path.")
