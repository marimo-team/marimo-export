from __future__ import annotations

import math
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jsonschema import Draft202012Validator
from marimo_export import StateSpace
from marimo_export.errors import SpecError
from marimo_export.spec import STATE_SPACE_SCHEMA
from marimo_export.wire import canonical_json_bytes

_SAFE = 2**53 - 1
_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(-_SAFE, _SAFE)
    | st.floats(-_SAFE, _SAFE, allow_nan=False, allow_infinity=False)
    | st.text(st.characters(exclude_categories=("Cs",)), max_size=6),
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=3), children, max_size=3)
    ),
    max_leaves=6,
)
_inputs = st.text(st.characters(exclude_categories=("Cs",)), min_size=1, max_size=7)
_state_names = st.from_regex(r"[A-Za-z][A-Za-z0-9 _.-]{0,10}[A-Za-z0-9]", fullmatch=True).filter(
    lambda name: not name.startswith("matrix-")
)
_domains = st.lists(_values, min_size=1, max_size=3, unique_by=canonical_json_bytes)


@st.composite
def _state_space_values(draw: st.DrawFn) -> dict[str, Any]:
    states = draw(
        st.dictionaries(_state_names, st.dictionaries(_inputs, _values, max_size=3), max_size=3)
    )
    matrix = draw(st.dictionaries(_inputs, _domains, max_size=3))
    if not states and not matrix:
        states = {"base": {}}
    names = [*states, *(f"matrix-{index:06d}" for index in range(_expansion(matrix)))]
    return {
        "schema": STATE_SPACE_SCHEMA,
        "default_state": draw(st.sampled_from(names)),
        "states": states,
        "matrix": matrix,
    }


def _expansion(matrix: dict[str, list[Any]]) -> int:
    return math.prod(len(domain) for domain in matrix.values()) if matrix else 0


def _reordered(data: st.DataObject, value: Any) -> Any:
    if isinstance(value, dict):
        keys = data.draw(st.permutations(list(value)))
        return {key: _reordered(data, value[key]) for key in keys}
    if isinstance(value, list):
        return [_reordered(data, item) for item in value]
    return value


def _value() -> dict[str, Any]:
    return {
        "schema": STATE_SPACE_SCHEMA,
        "default_state": "baseline",
        "states": {"baseline": {"metric": "CO2", "threshold": 0.5}},
        "matrix": {
            "threshold": [0.1, 0.2],
            "metric": ["CO2", "Light"],
        },
    }


def test_state_space_expands_a_deterministic_cartesian_matrix() -> None:
    state_space = StateSpace.from_value(_value())

    assert state_space.default_state == "baseline"
    assert state_space.states == {
        "baseline": {"metric": "CO2", "threshold": 0.5},
        "matrix-000000": {"metric": "CO2", "threshold": 0.1},
        "matrix-000001": {"metric": "CO2", "threshold": 0.2},
        "matrix-000002": {"metric": "Light", "threshold": 0.1},
        "matrix-000003": {"metric": "Light", "threshold": 0.2},
    }
    assert isinstance(state_space.states, MappingProxyType)
    assert StateSpace.from_value(state_space.to_value()) == state_space


def test_programmatic_state_space_uses_the_wire_contract() -> None:
    state_space = StateSpace(
        default_state="matrix-000000",
        matrix={"threshold": [0.25, 0.5, 0.75]},
    )

    assert tuple(state_space.states) == (
        "matrix-000000",
        "matrix-000001",
        "matrix-000002",
    )
    assert state_space.states["matrix-000001"] == {"threshold": 0.5}
    assert state_space.to_value() == {
        "schema": STATE_SPACE_SCHEMA,
        "default_state": "matrix-000000",
        "states": {
            "matrix-000000": {"threshold": 0.25},
            "matrix-000001": {"threshold": 0.5},
            "matrix-000002": {"threshold": 0.75},
        },
        "matrix": {},
    }


def test_state_space_json_schema_accepts_explicit_and_matrix_states() -> None:
    schema = StateSpace.json_schema()

    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(_value())
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["additionalProperties"] is False
    assert set(cast(dict[str, Any], schema["properties"])) == {
        "schema",
        "default_state",
        "states",
        "matrix",
    }


def test_state_space_file_and_yaml_text_share_validation(tmp_path: Path) -> None:
    source = tmp_path / "states.yaml"
    source.write_text(
        f"""schema: {STATE_SPACE_SCHEMA}
default_state: matrix-000000
matrix:
  mode: [first, second]
""",
        encoding="utf-8",
    )

    from_file = StateSpace.from_file(source)
    from_yaml = StateSpace.from_yaml(source.read_text(encoding="utf-8"), source=str(source))

    assert from_file == from_yaml
    assert from_file.states["matrix-000001"] == {"mode": "second"}


@pytest.mark.parametrize(
    "value",
    [
        {
            "schema": STATE_SPACE_SCHEMA,
            "default_state": "baseline",
            "states": {},
            "matrix": {},
        },
        {
            "schema": STATE_SPACE_SCHEMA,
            "default_state": "missing",
            "states": {"baseline": {}},
            "matrix": {},
        },
        {
            "schema": STATE_SPACE_SCHEMA,
            "default_state": "matrix-000000",
            "states": {},
            "matrix": {"mode": ["first", "first"]},
        },
        {
            "schema": STATE_SPACE_SCHEMA,
            "default_state": "matrix-000000",
            "states": {"matrix-000000": {}},
            "matrix": {"mode": ["first"]},
        },
    ],
)
def test_state_space_rejects_invalid_relations(value: dict[str, object]) -> None:
    with pytest.raises(SpecError) as raised:
        StateSpace.from_value(value)

    assert raised.value.code == "spec_value_invalid"


def test_state_space_bounds_cartesian_expansion() -> None:
    with pytest.raises(SpecError, match="exceeds 10000 states") as raised:
        StateSpace(
            default_state="matrix-000000",
            matrix={"left": list(range(101)), "right": list(range(100))},
        )

    assert raised.value.code == "spec_value_invalid"


def test_state_space_yaml_rejects_aliases_and_duplicate_keys() -> None:
    for text in (
        f"""schema: {STATE_SPACE_SCHEMA}
default_state: baseline
states: &states
  baseline: {{}}
matrix: *states
""",
        f"""schema: {STATE_SPACE_SCHEMA}
default_state: baseline
states: {{baseline: {{}}}}
states: {{other: {{}}}}
""",
    ):
        with pytest.raises(SpecError) as raised:
            StateSpace.from_yaml(text)
        assert raised.value.code == "spec_invalid"


@settings(max_examples=100)
@given(_state_space_values())
def test_state_space_round_trips_through_its_normalized_value(value: dict[str, Any]) -> None:
    state_space = StateSpace.from_value(value)
    restored = StateSpace.from_value(state_space.to_value())

    assert restored.digest == state_space.digest
    assert restored == state_space


@settings(max_examples=100)
@given(st.data(), _state_space_values())
def test_state_space_digest_ignores_key_order(data: st.DataObject, value: dict[str, Any]) -> None:
    assert StateSpace.from_value(_reordered(data, value)).digest == (
        StateSpace.from_value(value).digest
    )


@settings(max_examples=100)
@given(_state_space_values())
def test_state_space_holds_each_named_state_and_each_matrix_combination(
    value: dict[str, Any],
) -> None:
    state_space = StateSpace.from_value(value)

    assert len(state_space.states) == len(value["states"]) + _expansion(value["matrix"])


@settings(max_examples=100)
@given(st.data(), _inputs, _domains)
def test_state_space_rejects_a_matrix_domain_with_a_repeated_value(
    data: st.DataObject, name: str, domain: list[Any]
) -> None:
    repeated = data.draw(st.sampled_from(domain))
    if isinstance(repeated, (int, float)) and not isinstance(repeated, bool):
        repeated = data.draw(st.sampled_from([repeated, float(repeated)]))
    position = data.draw(st.integers(0, len(domain)))

    with pytest.raises(SpecError, match="duplicate values") as rejected:
        StateSpace(
            default_state="matrix-000000",
            matrix={name: [*domain[:position], repeated, *domain[position:]]},
        )
    assert rejected.value.code == "spec_value_invalid"


@pytest.mark.parametrize("name", ["lambda", "class", "rate-limit", "élan", "x.y"])
def test_state_space_accepts_any_nonempty_host_input_name(name: str) -> None:
    space = StateSpace(default_state="base", states={"base": {name: 1}}, matrix={name: [1, 2]})

    assert space.states["base"] == {name: 1}


@pytest.mark.parametrize("name", ["", "x" * 257])
def test_state_space_rejects_an_empty_or_oversized_input_name(name: str) -> None:
    with pytest.raises(SpecError) as raised:
        StateSpace(default_state="base", states={"base": {name: 1}})

    assert raised.value.code == "spec_value_invalid"
