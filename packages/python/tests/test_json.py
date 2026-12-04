from __future__ import annotations

import json
import math
from collections.abc import Callable
from hashlib import sha256
from typing import cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from marimo_export._json import (
    JsonValue,
    decode_json,
    decode_json_object,
    json_equal,
    json_value,
)
from marimo_export.wire import (
    canonical_json_bytes,
    canonical_json_sha256,
    parse_canonical_json,
    portable_json,
)

_SAFE = 2**53 - 1
_scalars = (
    st.none()
    | st.booleans()
    | st.integers(-_SAFE, _SAFE)
    | st.floats(-_SAFE, _SAFE, allow_nan=False, allow_infinity=False)
    | st.text(st.characters(exclude_categories=("Cs",)), max_size=8)
)
_portable = st.recursive(
    _scalars,
    lambda children: (
        st.lists(children, max_size=4)
        | st.dictionaries(
            st.text(st.characters(exclude_categories=("Cs",)), max_size=4), children, max_size=4
        )
    ),
    max_leaves=12,
)


def _equivalent(data: st.DataObject, value: JsonValue) -> JsonValue:
    """Draw a spelling of `value` with the same JSON meaning."""

    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        if value == 0:
            return data.draw(st.sampled_from([0, 0.0, -0.0]))
        if float(value).is_integer():
            return data.draw(st.sampled_from([int(value), float(value)]))
        return value
    if isinstance(value, list):
        return [_equivalent(data, item) for item in value]
    keys = data.draw(st.permutations(list(value)))
    return {key: _equivalent(data, value[key]) for key in keys}


def test_json_equal_preserves_json_types_and_number_semantics() -> None:
    left: JsonValue = {"second": [1, -0.0], "first": {"enabled": True}}
    right: JsonValue = {"first": {"enabled": True}, "second": [1.0, 0]}

    assert json_equal(left, right)
    assert not json_equal({"enabled": True}, {"enabled": 1})
    assert not json_equal({"value": None}, {"value": "null"})


def test_json_value_detaches_values_and_enforces_the_value_limit() -> None:
    source: dict[str, list[object]] = {"items": [1.0, True]}
    decoded = json_value(source)
    source["items"].append(None)

    assert isinstance(decoded, dict)
    assert isinstance(decoded["items"], list)
    assert decoded == {"items": [1.0, True]}
    assert type(decoded["items"][0]) is float

    with pytest.raises(ValueError, match="maximum JSON value count"):
        json_value({"first": 0, "second": 1}, max_values=4)
    with pytest.raises(ValueError, match="maximum JSON value count"):
        decode_json('{"first":0,"second":1}', max_values=4)


def test_decode_json_accepts_supported_text_and_buffer_inputs() -> None:
    expected = {"value": 1}
    for encoded in (
        '\n{"value":1}\t',
        b'\n{"value":1}\t',
        bytearray(b'\n{"value":1}\t'),
        memoryview(b'\n{"value":1}\t'),
    ):
        assert decode_json_object(encoded) == expected

    source = b'{"value":1}'
    backing = bytearray(len(source) * 2)
    backing[::2] = source
    with pytest.raises(TypeError, match="C-contiguous"):
        decode_json(memoryview(backing)[::2])


def test_decode_json_preserves_number_identity() -> None:
    decoded = decode_json('{"integer":1,"float":1.0,"negative_zero":-0,"zero_exponent":0e9999}')

    assert isinstance(decoded, dict)
    assert type(decoded["integer"]) is int
    assert type(decoded["float"]) is float
    assert decoded["float"] == 1.0
    assert type(decoded["negative_zero"]) is float
    assert math.copysign(1.0, decoded["negative_zero"]) == -1.0
    assert decoded["zero_exponent"] == 0.0


def test_decode_json_rejects_numbers_that_lose_portable_identity() -> None:
    for encoded, message in (
        ("1.00000000000000001", "loses its fractional component"),
        ("9007199254740992.0", "JavaScript safe range"),
        ("1" + "0" * 309 + ".1", "non-finite number"),
    ):
        with pytest.raises(ValueError, match=message):
            decode_json(encoded, "document")


def test_decode_json_rejects_malformed_and_duplicate_objects() -> None:
    with pytest.raises(ValueError, match="document is invalid JSON"):
        decode_json('{"value":[1,}', "document")

    with pytest.raises(ValueError, match="contains duplicate key 'a'"):
        decode_json(r'{"a":1,"\u0061":2}', "document")


def test_json_values_reject_unicode_surrogates() -> None:
    with pytest.raises(ValueError, match="Unicode scalar values"):
        decode_json(r'"\ud800"')
    with pytest.raises(ValueError, match="Unicode scalar values"):
        json_value("\ud800")


def test_json_diagnostics_are_bounded_and_escape_controls() -> None:
    key = "\x1b" + "x" * 2_000

    with pytest.raises(TypeError) as raised:
        json_value({key: object()}, "document")

    message = str(raised.value)
    assert r"\x1b" in message
    assert "\x1b" not in message
    assert len(message) < 1024


@pytest.mark.parametrize(
    ("convert", "value", "error", "message"),
    [
        (
            json_value,
            {"rows": [{"total": math.inf}]},
            ValueError,
            "document.'rows'.'[0]'.'total' must not contain NaN or infinity",
        ),
        (json_value, {"a": {1: 2}}, TypeError, "document.'a'.'<object key>' must be a string"),
        (
            portable_json,
            {"rows": [1, {"n": 2**53}]},
            ValueError,
            "document.'rows'.'[1]'.'n' integer must be within the JavaScript safe range",
        ),
    ],
)
def test_json_diagnostics_name_the_nested_value(
    convert: Callable[[object, str], object],
    value: object,
    error: type[Exception],
    message: str,
) -> None:
    with pytest.raises(error) as raised:
        convert(value, "document")

    assert str(raised.value) == message


def test_public_portable_json_api_detaches_and_fingerprints_vectors() -> None:
    source = {"items": [1, -0.0], "label": "ready"}
    portable = portable_json(source, "inputs")
    source["items"].append(2)

    assert portable == {"items": [1, 0], "label": "ready"}
    encoded = b'{"items":[1,0],"label":"ready"}'
    assert canonical_json_bytes(portable) == encoded
    assert canonical_json_sha256(portable) == sha256(encoded).hexdigest()

    with pytest.raises(ValueError, match="JavaScript safe range"):
        portable_json({"large": 2**53 + 1})


def test_parse_canonical_json_accepts_exact_text_and_returns_detached_values() -> None:
    encoded = b'{"items":[1,0],"label":"ready"}'
    for source in (
        encoded.decode(),
        encoded,
        bytearray(encoded),
        memoryview(encoded),
    ):
        assert parse_canonical_json(source, "observation") == {
            "items": [1, 0],
            "label": "ready",
        }

    mutable_source = bytearray(encoded)
    first = cast(dict[str, JsonValue], parse_canonical_json(mutable_source))
    mutable_source[:] = b"null"
    items = cast(list[JsonValue], first["items"])
    items.append(2)

    assert parse_canonical_json(encoded) == {"items": [1, 0], "label": "ready"}
    assert parse_canonical_json(b'["symbol","width"]') == ["symbol", "width"]


def test_parse_canonical_json_rejects_noncanonical_and_nonportable_values() -> None:
    for encoded in (
        b' {"items":[1,0],"label":"ready"}',
        b'{"label":"ready","items":[1,0]}',
        b'{"items":[1.0],"label":"ready"}',
        b'{"items":[-0],"label":"ready"}',
    ):
        with pytest.raises(ValueError, match="canonical portable JSON"):
            parse_canonical_json(encoded, "observation")

    with pytest.raises(ValueError, match="JavaScript safe range"):
        parse_canonical_json(b"9007199254740992", "observation")
    with pytest.raises(ValueError, match="duplicate key"):
        parse_canonical_json(b'{"value":1,"value":2}', "observation")
    with pytest.raises(ValueError, match="UTF-8"):
        parse_canonical_json(b"\xff", "observation")

    backing = bytearray(len(b"[1,2]") * 2)
    backing[::2] = b"[1,2]"
    with pytest.raises(TypeError, match="C-contiguous"):
        parse_canonical_json(memoryview(backing)[::2], "observation")


@settings(max_examples=200)
@given(st.data(), _portable, _portable)
def test_json_equality_matches_canonical_byte_equality(
    data: st.DataObject, left: JsonValue, other: JsonValue
) -> None:
    right = data.draw(st.sampled_from([_equivalent(data, left), other]))

    assert json_equal(left, right) == (canonical_json_bytes(left) == canonical_json_bytes(right))


@settings(max_examples=200)
@given(st.data(), _portable)
def test_canonical_bytes_ignore_key_order_and_number_spelling(
    data: st.DataObject, value: JsonValue
) -> None:
    assert canonical_json_bytes(_equivalent(data, value)) == canonical_json_bytes(value)


@settings(max_examples=200)
@given(_portable)
def test_parsing_canonical_bytes_returns_an_equal_value(value: JsonValue) -> None:
    encoded = canonical_json_bytes(value)
    parsed = parse_canonical_json(encoded)

    assert json_equal(parsed, value)
    assert canonical_json_bytes(parsed) == encoded


@settings(max_examples=200)
@given(
    _portable,
    st.booleans(),
    st.booleans(),
    st.sampled_from([(",", ":"), (", ", ": ")]),
)
def test_parse_canonical_json_accepts_exactly_the_canonical_spelling(
    value: JsonValue, ascii_only: bool, sort_keys: bool, separators: tuple[str, str]
) -> None:
    text = json.dumps(value, ensure_ascii=ascii_only, sort_keys=sort_keys, separators=separators)

    if text.encode() == canonical_json_bytes(value):
        assert json_equal(parse_canonical_json(text), value)
    else:
        with pytest.raises(ValueError, match="canonical portable JSON"):
            parse_canonical_json(text)


@given(st.integers(-_SAFE, _SAFE))
def test_integral_floats_encode_and_parse_as_integers(number: int) -> None:
    encoded = canonical_json_bytes(float(number))

    assert encoded == canonical_json_bytes(number) == str(number).encode()
    assert type(parse_canonical_json(encoded)) is int
