from __future__ import annotations

import dataclasses
import datetime
import decimal
import io
import json
import pathlib
import re
import subprocess
import sys
import uuid
from collections.abc import Sequence
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from marimo_export import Rules, Transform, is_text
from marimo_export.values import (
    RepresentationError,
    RepresentationRuleError,
    RepresentationTooLarge,
    RuleSet,
    represent,
)

_ARROW = "application/vnd.apache.arrow.stream"


def _json(value: object, rules: Sequence[Rules | RuleSet] = ()) -> Any:
    representation = represent(value, ["application/json"], rules=rules)
    assert representation.media_type == "application/json"
    return json.loads(representation.data)


def _arrow_table(data: bytes) -> Any:
    import pyarrow as pa

    return pa.ipc.open_stream(io.BytesIO(data)).read_all()


def _arrow_rows(data: bytes) -> list[dict[str, Any]]:
    return _arrow_table(data).to_pylist()


def _pydantic_order() -> Any:
    pydantic = pytest.importorskip("pydantic")

    class Item(pydantic.BaseModel):
        sku: str
        quantity: int

    class Order(pydantic.BaseModel):
        id: int
        placed: datetime.date
        items: list[Item]

    return Order


def test_pydantic_models_represent_as_json_without_rules() -> None:
    order = _pydantic_order()
    orders = [
        order(id=1, placed=datetime.date(2026, 1, 2), items=[{"sku": "a", "quantity": 2}]),
        order(id=2, placed=datetime.date(2026, 1, 3), items=[]),
    ]

    assert _json(orders) == [
        {"id": 1, "placed": "2026-01-02", "items": [{"sku": "a", "quantity": 2}]},
        {"id": 2, "placed": "2026-01-03", "items": []},
    ]
    assert _json({"latest": orders[1]}) == {
        "latest": {"id": 2, "placed": "2026-01-03", "items": []}
    }


def test_a_list_of_pydantic_models_represents_as_an_arrow_table() -> None:
    order = _pydantic_order()
    orders = [
        order(id=1, placed=datetime.date(2026, 1, 2), items=[{"sku": "a", "quantity": 2}]),
        order(id=2, placed=datetime.date(2026, 1, 3), items=[]),
    ]

    representation = represent(orders, [_ARROW])

    assert representation.media_type == _ARROW
    assert _arrow_rows(representation.data) == [
        {"id": 1, "placed": datetime.date(2026, 1, 2), "items": [{"sku": "a", "quantity": 2}]},
        {"id": 2, "placed": datetime.date(2026, 1, 3), "items": []},
    ]


def test_attrs_sets_uuids_and_paths_represent_as_json() -> None:
    attr = pytest.importorskip("attr")
    point = attr.make_class("Point", ["x", "y"])

    key = uuid.UUID("12345678-1234-5678-1234-567812345678")
    assert _json(
        {
            "point": point(1, 2),
            "tags": {"b", "a", "c"},
            "sizes": frozenset({3, 1, 2}),
            "key": key,
            "file": pathlib.PureWindowsPath("data\\rows.csv"),
        }
    ) == {
        "point": {"x": 1, "y": 2},
        "tags": ["a", "b", "c"],
        "sizes": [1, 2, 3],
        "key": "12345678-1234-5678-1234-567812345678",
        "file": "data/rows.csv",
    }


@dataclasses.dataclass
class _Reading:
    sensor: str
    value: float

    def _repr_json_(self) -> object:
        return {"display": f"{self.sensor}={self.value}"}


def test_json_asks_for_data_and_any_type_asks_for_display() -> None:
    reading = _Reading("t1", 2.5)

    assert _json(reading) == {"sensor": "t1", "value": 2.5}
    displayed = represent(reading, ["*/*"])
    assert displayed.media_type == "application/json"
    assert json.loads(displayed.data) == {"display": "t1=2.5"}


def test_display_falls_back_to_the_value_repr() -> None:
    assert represent({"total": 3}, []).data == b"{'total': 3}"
    assert represent({"total": 3}, []).media_type == "text/plain"


def test_a_caller_data_rule_wins_over_the_default() -> None:
    rules = RuleSet()
    rules.data(datetime.date, lambda day: day.toordinal())

    assert _json([datetime.date(2026, 1, 2)], [rules]) == [739618]
    assert _json([datetime.date(2026, 1, 2)]) == ["2026-01-02"]


def test_a_later_rules_source_wins_for_the_same_class() -> None:
    first, second = RuleSet(), RuleSet()
    first.data(_Reading, lambda reading: "first")
    second.data(_Reading, lambda reading: "second")

    assert _json(_Reading("t1", 1.0), [first, second]) == "second"


def test_a_rule_can_leave_a_value_to_the_next_rule() -> None:
    rules = RuleSet()
    rules.data(datetime.date, lambda day: "epoch" if day.year == 1970 else NotImplemented)

    assert _json([datetime.date(1970, 1, 1), datetime.date(2026, 1, 2)], [rules]) == [
        "epoch",
        "2026-01-02",
    ]


def test_rules_from_source_register_data_and_media_rules(tmp_path: pathlib.Path) -> None:
    source = tmp_path / "rules.py"
    source.write_text(
        "import datetime\n"
        "\n"
        "def register(rules):\n"
        "    rules.data(datetime.date, lambda day: day.strftime('%d/%m/%Y'))\n"
        "    rules.media(dict, 'application/vnd.example.totals+json',"
        " lambda totals: {'sum': sum(totals.values())})\n"
        "    rules.media(dict, 'application/x-example-count', lambda totals:"
        " len(totals).to_bytes(2, 'big'))\n",
        encoding="utf-8",
    )
    rules = [Rules.from_file(source)]

    assert _json({"day": datetime.date(2026, 1, 2)}, rules) == {"day": "02/01/2026"}
    vendor = represent({"a": 1, "b": 2}, ["application/vnd.example.totals+json"], rules=rules)
    assert json.loads(vendor.data) == {"sum": 3}
    binary = represent({"a": 1, "b": 2}, ["application/x-example-count"], rules=rules)
    assert binary.data == b"\x00\x02"


def test_a_failing_rules_source_names_its_file_and_line(tmp_path: pathlib.Path) -> None:
    source = tmp_path / "rules.py"
    source.write_text("def register(rules):\n    raise RuntimeError('no rules')\n", "utf-8")

    with pytest.raises(ValueError, match=re.escape(f"RuntimeError: no rules ({source}, line 2)")):
        represent(1, ["application/json"], rules=[Rules.from_file(source)])


def test_lazy_type_keys_match_loaded_modules_without_importing_others(
    tmp_path: pathlib.Path,
) -> None:
    script = (
        "import json, sys\n"
        "from marimo_export.values import RuleSet, represent\n"
        "rules = RuleSet()\n"
        "rules.data('decimal:Decimal', lambda value: 'decimal')\n"
        "rules.data('marimo_export_absent.module:Thing', lambda value: 'absent')\n"
        "import decimal\n"
        "answer = represent([decimal.Decimal(1)], ['application/json'], rules=[rules])\n"
        "print(answer.data.decode())\n"
        "print('marimo_export_absent' in sys.modules)\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, check=True, text=True
    )

    assert completed.stdout.split() == ['["decimal"]', "False"]


def test_a_value_without_a_data_rule_names_its_path_type_and_rule() -> None:
    class Owner:
        __slots__ = ("email", "name")

        def __init__(self) -> None:
            self.name, self.email = "Ada", "ada@example.com"

    with pytest.raises(RepresentationError) as raised:
        represent({"owners": [Owner()]}, ["application/json"])

    error = raised.value
    name = f"{Owner.__module__}:{Owner.__qualname__}"
    assert error.path == "/owners/0"
    assert error.value_type == name
    assert error.fix == (
        f'rules.data("{name}", lambda value: {{"email": value.email, "name": value.name}})'
    )
    assert error.accept == ("application/json",)
    assert error.available == ("*/*",)


def test_a_reference_cycle_names_the_path_that_closes_it() -> None:
    rows: list[object] = [{"id": 1}]
    rows.append({"parent": rows})

    with pytest.raises(RepresentationError) as raised:
        represent(rows, ["application/json"])

    assert raised.value.path == "/1/parent"
    assert raised.value.reasons[0].startswith("The item at /1/parent refers back to the value.")


def test_a_raising_caller_data_rule_fails_the_read_naming_the_item_and_its_source(
    tmp_path: pathlib.Path,
) -> None:
    source = tmp_path / "rules.py"
    source.write_text(
        "def register(rules):\n    rules.data('decimal:Decimal', lambda value: int('x'))\n",
        encoding="utf-8",
    )

    with pytest.raises(RepresentationRuleError) as raised:
        represent(
            {"now": decimal.Decimal(1)}, ["application/json"], rules=[Rules.from_file(source)]
        )

    assert raised.value.path == "/now"
    assert f"ValueError: invalid literal for int() with base 10: 'x' ({source}, line 2)" in str(
        raised.value
    )
    assert raised.value.fix is None


def test_records_that_disagree_name_the_row_and_key() -> None:
    rows = [{"day": 1, "score": 2.5}, {"day": 2, "score": 3}, {"day": 3}]

    with pytest.raises(RepresentationError) as raised:
        represent(rows, [_ARROW])

    assert raised.value.path == "/2/score"
    assert raised.value.reasons[0].startswith('Row 2 has no "score", which earlier rows have.')


def test_records_that_change_kind_name_the_row_and_key() -> None:
    rows = [{"owner": {"name": "Ada"}}, {"owner": {"name": None}}, {"owner": {"name": 7}}]

    with pytest.raises(RepresentationError) as raised:
        represent(rows, [_ARROW])

    assert raised.value.path == "/2/owner/name"
    assert "holds a number" in raised.value.reasons[0]


def test_records_with_nested_records_and_missing_values_represent_as_arrow() -> None:
    rows = [{"day": 1, "owner": {"name": "Ada"}}, {"day": 2, "owner": None}]

    assert _arrow_rows(represent(rows, [_ARROW]).data) == rows


def test_a_mapping_offers_a_transform_for_an_arrow_table() -> None:
    with pytest.raises(RepresentationError) as raised:
        represent({"day": [1, 2]}, [_ARROW])

    assert raised.value.fix is not None and raised.value.fix.startswith("a transform")


def test_transforms_and_rules_are_identified_by_their_source() -> None:
    transform = Transform("lambda rows: rows[:3]")
    moved = Transform("lambda rows: rows[:3]", filename="other.py")

    assert transform == moved
    assert transform.sha256 == moved.sha256
    assert transform.sha256 != Transform("lambda rows: rows[:4]").sha256
    assert Transform("def f(x): return x", "f").sha256 != Transform("def f(x): return x").sha256
    assert Rules("def register(rules): pass").sha256 != transform.sha256


@pytest.mark.parametrize(
    ("media_type", "text"),
    [
        ("text/csv", True),
        ("application/json", True),
        ("application/vnd.example+json", True),
        ("image/svg+xml", True),
        ("application/javascript", True),
        ("application/vnd.marimo+mimebundle", True),
        ("image/png", False),
        ("application/vnd.apache.arrow.stream", False),
    ],
)
def test_is_text_names_utf8_media_types(media_type: str, text: bool) -> None:
    assert is_text(media_type) is text


class _Base:
    pass


class _Middle(_Base):
    pass


class _Leaf(_Middle):
    pass


_HIERARCHY = (_Base, _Middle, _Leaf)


@given(st.lists(st.tuples(st.integers(0, 2), st.sampled_from(_HIERARCHY)), max_size=8))
def test_the_nearest_class_wins_and_a_later_source_wins_for_the_same_class(
    registrations: list[tuple[int, type]],
) -> None:
    sources = [RuleSet(), RuleSet(), RuleSet()]
    for position, (source, kind) in enumerate(registrations):
        sources[source].data(kind, lambda value, label=[source, kind.__name__, position]: label)
    expected = next(
        (
            [
                source,
                kind.__name__,
                max(p for p, r in enumerate(registrations) if r == (source, kind)),
            ]
            for kind in _Leaf.__mro__
            for source in (2, 1, 0)
            if (source, kind) in registrations
        ),
        None,
    )

    if expected is None:
        with pytest.raises(RepresentationError):
            _json(_Leaf(), sources)
    else:
        assert _json(_Leaf(), sources) == expected


def test_every_caller_rule_wins_over_the_defaults() -> None:
    rules = RuleSet()
    rules.data(object, lambda value: "caller")

    assert _json({"day": datetime.date(2026, 1, 2)}, [rules]) == {"day": "caller"}


_JSON = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=4), children, max_size=4)
    ),
    max_leaves=20,
)


@given(_JSON)
def test_json_data_represents_as_itself(value: object) -> None:
    assert _json(value) == value


@given(st.sets(st.one_of(st.integers(), st.text(max_size=3)), max_size=8))
def test_equal_sets_represent_as_equal_bytes(members: set[object]) -> None:
    reordered = set(reversed(list(members)))
    assert (
        represent(members, ["application/json"]).data
        == represent(reordered, ["application/json"]).data
    )


class _Token:
    def __init__(self, name: str) -> None:
        self.name = name


def test_a_set_converted_by_a_caller_rule_sorts_by_its_members_json() -> None:
    rules = RuleSet()
    rules.data(_Token, lambda token: token.name)
    tokens = {_Token(name) for name in ("pear", "apple", "fig", "kiwi", "date", "lime")}

    assert _json(tokens, [rules]) == ["apple", "date", "fig", "kiwi", "lime", "pear"]


def test_a_set_sorts_numbers_by_value_and_mixed_members_by_kind() -> None:
    assert _json({1, 2, 10, 3}) == [1, 2, 3, 10]
    assert _json({2.5, -1, 10, 0.25}) == [-1, 0.25, 2.5, 10]
    assert _json({"b", 3, None, True, (2, 1), (1, 9), "a", 1.5}) == [
        None,
        True,
        1.5,
        3,
        "a",
        "b",
        [1, 9],
        [2, 1],
    ]


def test_strings_represent_as_plain_text_and_markdown() -> None:
    plain = represent("total: 3", ["text/plain"])
    markdown = represent("# Total", ["text/markdown"])

    assert (plain.media_type, plain.data) == ("text/plain", b"total: 3")
    assert (markdown.media_type, markdown.data) == ("text/markdown", b"# Total")


@pytest.mark.parametrize("value", [b"\x00\x01", bytearray(b"\x00\x01"), memoryview(b"\x00\x01")])
def test_bytes_represent_as_an_octet_stream(value: object) -> None:
    answer = represent(value, ["application/octet-stream"])

    assert (answer.media_type, answer.data) == ("application/octet-stream", b"\x00\x01")


def test_a_refusal_names_an_accept_entry_that_works() -> None:
    with pytest.raises(RepresentationError) as raised:
        represent("total: 3", ["image/png"])

    assert "text/plain" in raised.value.available
    assert raised.value.fix == 'accept "text/plain"'


def test_a_refusal_without_a_working_type_names_a_media_rule() -> None:
    with pytest.raises(RepresentationError) as raised:
        represent(_Token("a"), ["image/png"])

    name = f"{_Token.__module__}:{_Token.__qualname__}"
    assert raised.value.fix == f'rules.media("{name}", "image/png", lambda value: ...)'


def test_a_raising_media_rule_fails_the_read_naming_its_source_and_line(
    tmp_path: pathlib.Path,
) -> None:
    source = tmp_path / "rules.py"
    source.write_text(
        "def register(rules):\n"
        "    rules.media('pyarrow:Table', 'application/vnd.apache.arrow.stream', broken)\n"
        "\n"
        "def broken(table):\n"
        "    raise RuntimeError('no arrow')\n",
        encoding="utf-8",
    )
    pa = pytest.importorskip("pyarrow")
    table = pa.table({"day": [1, 2]})

    with pytest.raises(RepresentationRuleError) as raised:
        represent(table, [_ARROW, "application/json"], rules=[Rules.from_file(source)])

    assert f"RuntimeError: no arrow ({source}, line 5)" in str(raised.value)


def test_a_media_rule_returning_invalid_json_fails_the_read() -> None:
    rules = RuleSet()
    rules.media(_Reading, "application/json", lambda reading: {"x": float("inf")})

    with pytest.raises(RepresentationError) as raised:
        represent(_Reading("t", 1.0), ["application/json"], rules=[rules])

    assert raised.value.path == "/x"


def test_a_media_rule_returning_neither_bytes_nor_text_fails_the_read() -> None:
    rules = RuleSet()
    rules.media(_Reading, "image/png", lambda reading: 7)

    with pytest.raises(RepresentationRuleError, match="returned a builtins:int"):
        represent(_Reading("t", 1.0), ["image/png", "application/json"], rules=[rules])


def test_a_media_rule_can_leave_a_value_to_the_next_rule() -> None:
    rules = RuleSet()
    rules.media(_Reading, "text/plain", lambda reading: NotImplemented)
    rules.media(object, "text/plain", lambda value: "fallback")

    assert represent(_Reading("t", 1.0), ["text/plain"], rules=[rules]).data == b"fallback"


def test_data_beyond_the_json_limit_leaves_the_next_accepted_type() -> None:
    pl = pytest.importorskip("polars")
    frame = pl.DataFrame({"day": range(60_000), "score": [1.5] * 60_000})

    answer = represent(frame, ["application/json", _ARROW])

    assert answer.media_type == _ARROW
    assert len(_arrow_rows(answer.data)) == 60_000


def test_data_beyond_the_json_limit_names_the_available_types_and_a_fix() -> None:
    pl = pytest.importorskip("polars")
    frame = pl.DataFrame({"day": range(60_000), "score": [1.5] * 60_000})

    with pytest.raises(RepresentationTooLarge) as raised:
        represent(frame, ["application/json"])

    assert _ARROW in raised.value.available
    assert raised.value.fix is not None and _ARROW in raised.value.fix


def test_a_record_whose_nested_list_changes_kind_names_the_item() -> None:
    with pytest.raises(RepresentationError) as raised:
        represent([{"a": [1, "x"]}], [_ARROW])

    assert raised.value.path == "/0/a/1"


def test_records_keep_dates_times_durations_decimals_and_bytes_in_arrow() -> None:
    zone = datetime.timezone(datetime.timedelta(hours=2))
    rows = [
        {
            "day": datetime.date(2026, 1, 2),
            "at": datetime.datetime(2026, 1, 2, 3, 4, tzinfo=zone),
            "local": datetime.datetime(2026, 1, 2, 3, 4),
            "clock": datetime.time(5, 6),
            "took": datetime.timedelta(seconds=90),
            "price": decimal.Decimal("12.345"),
            "blob": b"\x00\x01",
            "tags": [{"name": "a", "since": datetime.date(2025, 1, 1)}],
        },
        {
            "day": None,
            "at": datetime.datetime(2026, 1, 2, 1, 4, tzinfo=datetime.timezone.utc),
            "local": None,
            "clock": None,
            "took": None,
            "price": decimal.Decimal("1.5"),
            "blob": None,
            "tags": [],
        },
    ]

    table = _arrow_table(represent(rows, [_ARROW]).data)

    utc = datetime.timezone.utc
    assert table.to_pylist() == [
        {**rows[0], "at": datetime.datetime(2026, 1, 2, 1, 4, tzinfo=utc)},
        {**rows[1], "price": decimal.Decimal("1.500")},
    ]
    assert str(table.schema.field("at").type) == "timestamp[us, tz=UTC]"
    assert str(table.schema.field("price").type) == "decimal128(38, 3)"


def test_records_that_mix_aware_and_naive_datetimes_name_the_row_and_key() -> None:
    rows = [
        {"at": datetime.datetime(2026, 1, 2, tzinfo=datetime.timezone.utc)},
        {"at": datetime.datetime(2026, 1, 2)},
    ]

    with pytest.raises(RepresentationError) as raised:
        represent(rows, [_ARROW])

    assert raised.value.path == "/1/at"


def test_a_caller_data_rule_converts_a_date_in_records() -> None:
    rules = RuleSet()
    rules.data(datetime.date, lambda day: day.toordinal())

    answer = represent([{"day": datetime.date(2026, 1, 2)}], [_ARROW], rules=[rules])

    assert _arrow_rows(answer.data) == [{"day": 739618}]


def test_an_import_error_in_a_caller_rule_fails_the_read(tmp_path: pathlib.Path) -> None:
    source = tmp_path / "rules.py"
    source.write_text(
        "def register(rules):\n"
        "    rules.media(list, 'application/json', missing)\n"
        "\n"
        "def missing(rows):\n"
        "    import marimo_export_absent_package\n",
        encoding="utf-8",
    )

    with pytest.raises(RepresentationRuleError) as raised:
        represent([1, 2], ["application/json"], rules=[Rules.from_file(source)])

    assert (
        f"ModuleNotFoundError: No module named 'marimo_export_absent_package' ({source}, line 5)"
        in (str(raised.value))
    )


def test_a_rule_failure_fails_the_read_before_a_later_accepted_type() -> None:
    rules = RuleSet()
    rules.media(str, "text/plain", lambda text: int(text))

    with pytest.raises(RepresentationRuleError, match="ValueError"):
        represent("total: 3", ["text/plain", "*/*"], rules=[rules])


def test_a_refusal_names_an_available_type_before_a_data_rule() -> None:
    pyplot = pytest.importorskip("matplotlib.pyplot")
    figure, axes = pyplot.subplots()
    axes.plot([1, 2])

    with pytest.raises(RepresentationError) as raised:
        represent(figure, ["application/json"])
    pyplot.close(figure)

    assert "image/png" in raised.value.available
    assert raised.value.fix == 'accept "image/png"'


def test_display_json_is_not_an_available_data_type() -> None:
    class Owner:
        def _repr_json_(self) -> object:
            return {"owner": "Ada"}

    with pytest.raises(RepresentationError) as raised:
        represent(Owner(), ["application/json"])

    assert raised.value.available == ("*/*",)


def test_sets_of_equal_records_represent_as_the_same_bytes_under_any_hash_seed() -> None:
    script = (
        "import enum, sys\n"
        "from marimo_export.values import RuleSet, represent\n"
        "class Pair:\n"
        "    def __init__(self, *items):\n"
        "        self.items = items\n"
        "class Shape(enum.Enum):\n"
        "    WIDE = Pair(('x', 1), ('y', 2))\n"
        "    TALL = Pair(('y', 2), ('x', 1))\n"
        "rules = RuleSet()\n"
        "rules.data(Pair, lambda pair: dict(pair.items))\n"
        "members = {Shape.WIDE, Shape.TALL}\n"
        "sys.stdout.write(represent(members, ['application/json'], rules=[rules]).data.decode())\n"
    )

    outputs = {
        subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            check=True,
            text=True,
            env={**__import__("os").environ, "PYTHONHASHSEED": seed},
        ).stdout
        for seed in ("1", "3")
    }

    assert len(outputs) == 1


@pytest.fixture(params=["polars", "pyarrow"])
def records_library(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    pytest.importorskip("pyarrow")
    if request.param == "polars":
        pytest.importorskip("polars")
    else:
        monkeypatch.delitem(sys.modules, "polars", raising=False)
    return request.param


def test_records_refuse_a_decimal_beyond_38_digits_at_the_column_scale(
    records_library: str,
) -> None:
    rows = [{"price": decimal.Decimal("9" * 37)}, {"price": decimal.Decimal("0.01")}]

    with pytest.raises(RepresentationError) as raised:
        represent(rows, [_ARROW])

    assert raised.value.path == "/0/price"
    assert "38" in str(raised.value)


@pytest.mark.parametrize(
    ("row", "path"),
    [
        ({"count": 2**63}, "/0/count"),
        ({"clock": datetime.time(5, 6, tzinfo=datetime.timezone.utc)}, "/0/clock"),
    ],
)
def test_records_refuse_values_an_arrow_column_cannot_hold(
    records_library: str, row: dict[str, object], path: str
) -> None:
    with pytest.raises(RepresentationError) as raised:
        represent([row], [_ARROW])

    assert raised.value.path == path


def test_records_have_one_arrow_schema_under_polars_and_pyarrow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("polars")
    rows = [
        {
            "count": 1,
            "score": 1.5,
            "ok": True,
            "name": "a",
            "blob": b"\x00",
            "day": datetime.date(2026, 1, 2),
            "at": datetime.datetime(2026, 1, 2, 3, 4),
            "utc": datetime.datetime(2026, 1, 2, tzinfo=datetime.timezone.utc),
            "clock": datetime.time(5, 6, 7, 8),
            "took": datetime.timedelta(seconds=90),
            "price": decimal.Decimal("12.345"),
            "owner": {"name": "Ada"},
            "sizes": [1, 2],
            "tags": [{"label": "x"}],
        },
        {
            "count": None,
            "score": None,
            "ok": None,
            "name": None,
            "blob": None,
            "day": None,
            "at": None,
            "utc": None,
            "clock": None,
            "took": None,
            "price": decimal.Decimal("1.5"),
            "owner": None,
            "sizes": [],
            "tags": [],
        },
    ]

    under_polars = _arrow_table(represent(rows, [_ARROW]).data)
    monkeypatch.delitem(sys.modules, "polars")
    under_pyarrow = _arrow_table(represent(rows, [_ARROW]).data)

    assert under_polars.schema == under_pyarrow.schema
    assert under_polars.to_pylist() == under_pyarrow.to_pylist()
