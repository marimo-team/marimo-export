from __future__ import annotations

import itertools
import keyword
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from hashlib import sha256
from types import MappingProxyType
from typing import Annotated, ClassVar, Literal, TypeAlias, cast

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
)
from pydantic.json_schema import GenerateJsonSchema
from typing_extensions import TypeAliasType

from marimo_export._config_file import decode_yaml, load_config
from marimo_export._diagnostics import safe_diagnostic
from marimo_export._json import (
    JsonObject,
    JsonValue,
    canonical_bytes,
    decode_json_object,
    json_object,
)
from marimo_export._limits import MAX_NAME_BYTES, MAX_STATES
from marimo_export.errors import SpecError
from marimo_export.wire import FrozenJsonObject, _freeze_json

STATE_SPACE_SCHEMA = "marimo-export.states.v1"

StrPath: TypeAlias = str | os.PathLike[str]

_MAX_VALIDATION_ERRORS = 8
_MAX_ERROR_MESSAGE_CHARS = 2_048
_MAX_SAFE_INTEGER = 2**53 - 1
_UNICODE_SCALAR_LOOKAHEAD = r"(?![\s\S]*[\uD800-\uDFFF])"
_TRUE_END = r"(?![\s\S])"
_UNICODE_STRING_PATTERN = rf"^{_UNICODE_SCALAR_LOOKAHEAD}[\s\S]*{_TRUE_END}"
_EXPORT_NAME_PATTERN = (
    rf"^{_UNICODE_SCALAR_LOOKAHEAD}(?![\s\S]*[\u0000-\u001f\u007f])[\s\S]+{_TRUE_END}"
)
_IDENTIFIER_COMPONENT = r"(?:[A-Za-z_]|[^\u0000-\u007f])(?:[A-Za-z0-9_]|[^\u0000-\u007f])*"
_IDENTIFIER_PATTERN = rf"^{_UNICODE_SCALAR_LOOKAHEAD}{_IDENTIFIER_COMPONENT}{_TRUE_END}"


def _validate_export_name(value: object) -> object:
    if not isinstance(value, str):
        return value
    if (
        not value
        or value != value.strip()
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise ValueError("must be a non-empty name without surrounding whitespace or controls")
    if len(value.encode("utf-8")) > MAX_NAME_BYTES:
        raise ValueError(f"must contain at most {MAX_NAME_BYTES} UTF-8 bytes")
    return value


def _validate_identifier(value: object) -> object:
    if not isinstance(value, str):
        return value
    if (
        not value.isidentifier()
        or keyword.iskeyword(value)
        or len(value.encode("utf-8")) > MAX_NAME_BYTES
    ):
        raise ValueError(
            f"must be a non-keyword Python identifier of at most {MAX_NAME_BYTES} UTF-8 bytes"
        )
    return value


_UnicodeStringWire = TypeAliasType(
    "_UnicodeStringWire",
    Annotated[
        str,
        StringConstraints(strict=True, pattern=_UNICODE_STRING_PATTERN),
    ],
)
_ExportNameWire = TypeAliasType(
    "_ExportNameWire",
    Annotated[
        str,
        StringConstraints(strict=True, pattern=_EXPORT_NAME_PATTERN),
        BeforeValidator(_validate_export_name),
    ],
)
_IdentifierWire = TypeAliasType(
    "_IdentifierWire",
    Annotated[
        str,
        StringConstraints(strict=True, pattern=_IDENTIFIER_PATTERN),
        BeforeValidator(_validate_identifier),
    ],
)
_SafeIntegerWire = Annotated[
    int,
    Field(strict=True, ge=-_MAX_SAFE_INTEGER, le=_MAX_SAFE_INTEGER),
]
_FiniteNumberWire = Annotated[
    float,
    Field(
        strict=True,
        allow_inf_nan=False,
        ge=-_MAX_SAFE_INTEGER,
        le=_MAX_SAFE_INTEGER,
    ),
]
_PortableValueWire = TypeAliasType(
    "_PortableValueWire",
    bool
    | _UnicodeStringWire
    | _SafeIntegerWire
    | _FiniteNumberWire
    | list["_PortableValueWire"]
    | dict[_UnicodeStringWire, "_PortableValueWire"]
    | None,
)
_PortableDomainWire = TypeAliasType(
    "_PortableDomainWire",
    Annotated[list[_PortableValueWire], Field(min_length=1)],
)


class _StateSpaceWire(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        regex_engine="python-re",
        strict=True,
        validate_default=True,
        title="marimo-export state space",
        json_schema_extra={
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "https://marimo.io/schemas/marimo-export/states.v1.json",
        },
    )

    schema_: Literal["marimo-export.states.v1"] = Field(alias="schema")
    default_state: _ExportNameWire
    states: dict[_ExportNameWire, dict[_IdentifierWire, _PortableValueWire]] = Field(
        default_factory=dict
    )
    matrix: dict[_IdentifierWire, _PortableDomainWire] = Field(default_factory=dict)


class _StateSpaceSchemaGenerator(GenerateJsonSchema):
    _NAMES: ClassVar[dict[str, str]] = {
        "_UnicodeStringWire": "unicode_string",
        "_ExportNameWire": "export_name",
        "_IdentifierWire": "python_identifier",
        "_PortableValueWire": "portable_input_value",
        "_PortableDomainWire": "portable_input_domain",
    }

    def normalize_name(self, name: str) -> str:
        normalized = super().normalize_name(name)
        return self._NAMES.get(normalized, normalized)


def _state_mapping_value(
    states: Mapping[str, Mapping[str, JsonValue]],
) -> JsonObject:
    if not isinstance(states, Mapping):
        raise TypeError("states must be a mapping")
    values: JsonObject = {}
    for name, row in states.items():
        if not isinstance(name, str):
            raise TypeError("state names must be strings")
        if not isinstance(row, Mapping):
            raise TypeError(f"states[{name!r}] must be a mapping")
        values[name] = cast(JsonValue, dict(row))
    return values


def _matrix_mapping_value(matrix: Mapping[str, list[JsonValue]]) -> JsonObject:
    if not isinstance(matrix, Mapping):
        raise TypeError("matrix must be a mapping")
    values: JsonObject = {}
    for name, domain in matrix.items():
        if not isinstance(name, str):
            raise TypeError("matrix input names must be strings")
        if not isinstance(domain, list):
            raise TypeError(f"matrix[{name!r}] must be a list")
        values[name] = cast(JsonValue, list(domain))
    return values


@dataclass(frozen=True, slots=True, init=False)
class StateSpace:
    """Declare named input rows and a finite Cartesian matrix for a recording."""

    default_state: str
    states: Mapping[str, FrozenJsonObject]
    digest: str
    _wire_bytes: bytes = field(repr=False)

    def __init__(
        self,
        *,
        default_state: str,
        states: Mapping[str, Mapping[str, JsonValue]] | None = None,
        matrix: Mapping[str, list[JsonValue]] | None = None,
    ) -> None:
        state_values = _state_mapping_value(states or {})
        matrix_values = _matrix_mapping_value(matrix or {})
        decoded = self._decode(
            {
                "schema": STATE_SPACE_SCHEMA,
                "default_state": default_state,
                "states": state_values,
                "matrix": matrix_values,
            }
        )
        object.__setattr__(self, "default_state", decoded.default_state)
        object.__setattr__(self, "states", decoded.states)
        object.__setattr__(self, "digest", decoded.digest)
        object.__setattr__(self, "_wire_bytes", decoded._wire_bytes)

    @classmethod
    def _create(cls, wire: _StateSpaceWire) -> StateSpace:
        expanded: dict[str, JsonObject] = {
            name: cast(JsonObject, dict(wire.states[name])) for name in wire.states
        }
        if wire.matrix:
            names = sorted(wire.matrix)
            domains = [wire.matrix[name] for name in names]
            size = 1
            for name, domain in zip(names, domains, strict=True):
                identities = {canonical_bytes(value) for value in domain}
                if len(identities) != len(domain):
                    raise SpecError(
                        f"state space.matrix.{name} contains duplicate values",
                        code="spec_value_invalid",
                    )
                size *= len(domain)
                if size > MAX_STATES:
                    raise SpecError(
                        f"state space exceeds {MAX_STATES} states",
                        code="spec_value_invalid",
                    )
            for index, values in enumerate(itertools.product(*domains)):
                state_name = f"matrix-{index:06d}"
                if state_name in expanded:
                    raise SpecError(
                        f"state name {state_name!r} is reserved for matrix rows",
                        code="spec_value_invalid",
                    )
                expanded[state_name] = dict(zip(names, values, strict=True))
        if not expanded:
            raise SpecError(
                "state space must declare states or a matrix",
                code="spec_value_invalid",
            )
        if len(expanded) > MAX_STATES:
            raise SpecError(
                f"state space exceeds {MAX_STATES} states",
                code="spec_value_invalid",
            )
        if wire.default_state not in expanded:
            raise SpecError(
                "default_state must name a declared state",
                code="spec_value_invalid",
            )
        ordered = {name: expanded[name] for name in sorted(expanded)}
        value: JsonObject = {
            "schema": STATE_SPACE_SCHEMA,
            "default_state": wire.default_state,
            "states": cast(JsonValue, ordered),
            "matrix": {},
        }
        wire_bytes = canonical_bytes(value)
        instance = object.__new__(cls)
        object.__setattr__(instance, "default_state", wire.default_state)
        object.__setattr__(
            instance,
            "states",
            MappingProxyType(
                {name: cast(FrozenJsonObject, _freeze_json(ordered[name])) for name in ordered}
            ),
        )
        object.__setattr__(instance, "digest", sha256(wire_bytes).hexdigest())
        object.__setattr__(instance, "_wire_bytes", wire_bytes)
        return instance

    @classmethod
    def _decode(cls, value: object) -> StateSpace:
        try:
            root = json_object(value, "state space")
            return cls._create(_StateSpaceWire.model_validate(root))
        except SpecError:
            raise
        except ValidationError as error:
            raise SpecError(
                _validation_message(error, root="state space"),
                code=_spec_error_code(error),
            ) from error
        except (TypeError, ValueError) as error:
            raise SpecError(
                safe_diagnostic(error, maximum_chars=_MAX_ERROR_MESSAGE_CHARS),
                code="spec_value_invalid",
            ) from error

    @classmethod
    def from_value(cls, value: object) -> StateSpace:
        """Validate a state-space wire value and expand its matrix."""

        if isinstance(value, StateSpace):
            return value
        return cls._decode(value)

    @classmethod
    def from_yaml(
        cls,
        text: str | bytes,
        *,
        source: str = "<memory>",
    ) -> StateSpace:
        """Load a strict state space from UTF-8 YAML."""

        return cls.from_value(decode_yaml(text, source=source, label="state space"))

    @classmethod
    def from_file(cls, path: StrPath) -> StateSpace:
        """Load a strict UTF-8 JSON or YAML state space."""

        return cls.from_value(load_config(path, label="state space"))

    @classmethod
    def json_schema(cls) -> JsonObject:
        """Return a detached Draft 2020-12 authoring schema."""

        schema = _StateSpaceWire.model_json_schema(
            by_alias=True,
            schema_generator=_StateSpaceSchemaGenerator,
        )
        return json_object(schema, "state space schema")

    def to_value(self) -> JsonObject:
        """Return the normalized explicit state-space value."""

        return decode_json_object(self._wire_bytes, "state space")


def _spec_error_code(error: ValidationError) -> str:
    items = error.errors(include_url=False)
    locations = [tuple(item.get("loc", ())) for item in items]
    if any("states" in location or "matrix" in location for location in locations):
        return "spec_value_invalid"
    return "spec_invalid"


def _validation_message(error: ValidationError, *, root: str = "spec") -> str:
    messages: list[str] = []
    items = error.errors(include_url=False, include_context=False, include_input=False)
    for item in items[:_MAX_VALIDATION_ERRORS]:
        location = _validation_path(
            cast(tuple[object, ...], item.get("loc", ())),
            root=root,
        )
        kind = item.get("type")
        if kind == "extra_forbidden":
            parent = _validation_path(tuple(item["loc"][:-1]), root=root)
            message = f"{parent} does not accept {item['loc'][-1]!r}"
        elif kind == "missing":
            parent = _validation_path(tuple(item["loc"][:-1]), root=root)
            message = f"{parent} is missing {item['loc'][-1]!r}"
        elif kind == "too_short" and "matrix" in item.get("loc", ()):
            message = f"{location}: must contain at least one value"
        else:
            detail = str(item.get("msg", "validation failed")).removeprefix("Value error, ")
            message = f"{location}: {detail}"
        if message not in messages:
            messages.append(message)
    remaining = len(items) - len(items[:_MAX_VALIDATION_ERRORS])
    if remaining:
        messages.append(f"{root}: {remaining} additional validation errors")
    return safe_diagnostic(
        ". ".join(messages),
        maximum_chars=_MAX_ERROR_MESSAGE_CHARS,
    )


def _validation_path(location: tuple[object, ...], *, root: str = "spec") -> str:
    path = root
    for part in location:
        if isinstance(part, str) and part.startswith("function-after["):
            continue
        path += f"[{part}]" if isinstance(part, int) else f".{part}"
    return path


__all__ = ["STATE_SPACE_SCHEMA", "StateSpace"]
