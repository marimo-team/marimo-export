from __future__ import annotations

import ast

from hypothesis import given, settings
from hypothesis import strategies as st
from marimo_export._json import JsonValue
from marimo_export._overrides import ends_with_semicolon, ordinary_cell_code


def test_ordinary_override_precedes_the_authored_final_expression() -> None:
    code = ordinary_cell_code(
        "shared = []\nsymbols = ('AAPL',)\nshared",
        ("symbols",),
        {"symbols": ["MSFT", "GOOGL"]},
    )
    module = ast.parse(code)

    assert ast.unparse(module.body[-2]) == "symbols = ['MSFT', 'GOOGL']"
    assert ast.unparse(module.body[-1]) == "shared"
    namespace: dict[str, object] = {}
    exec(code, namespace)
    assert namespace["shared"] == [] and namespace["symbols"] == ["MSFT", "GOOGL"]


def test_ordinary_override_splices_same_line_and_multiline_source() -> None:
    same_line = ordinary_cell_code("amount = 1; amount  # shown", ("amount",), {"amount": 4})
    multiline = ordinary_cell_code(
        "amount = 1\n(\n    amount * 2  # shown\n)\n",
        ("amount",),
        {"amount": 4},
    )

    assert same_line == "amount = 1; amount = 4; amount  # shown"
    assert multiline == "amount = 1\namount = 4; (\n    amount * 2  # shown\n)\n"


def test_ordinary_override_preserves_authored_traceback_line() -> None:
    code = ordinary_cell_code(
        "amount = 1\n# keep this line\n1 / 0  # authored failure\n",
        ("amount",),
        {"amount": 4},
    )

    try:
        exec(compile(code, "cell.py", "exec"), {})
    except ZeroDivisionError as error:
        traceback = error.__traceback__
        assert traceback is not None
        assert traceback.tb_next is not None
        assert traceback.tb_next.tb_lineno == 3
    else:
        raise AssertionError("transient cell did not execute its final expression")
    assert "# keep this line" in code
    assert "# authored failure" in code


def test_ordinary_override_keeps_trailing_semicolon_suppression() -> None:
    code = ordinary_cell_code(
        "amount = 1; amount;  # suppress output\n",
        ("amount",),
        {"amount": 4},
    )

    assert code == "amount = 1; amount;  # suppress output\namount = 4;\n"


# Characters that `str.splitlines` treats as line breaks while Python source
# lines end only at \n, \r\n, or \r.
_SPLITLINES_ONLY = "\v\x0c\x1c\x1d\x1e\x85\u2028\u2029"
_literal_text = st.text(alphabet=st.sampled_from(f"aé€😀 {_SPLITLINES_ONLY}"), max_size=6)
_portable = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(max_size=4),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=3), inner, max_size=3)
    ),
    max_leaves=6,
)


@st.composite
def _cells(draw: st.DrawFn) -> tuple[str, dict[str, JsonValue]]:
    newline = draw(st.sampled_from(["\n", "\r\n", "\r"]))
    lines = []
    for index in range(draw(st.integers(0, 3))):
        lines.append(f'text_{index} = "{draw(_literal_text)}"')
        if draw(st.booleans()):
            lines.append(f"# {draw(_literal_text)}")
    lines.append(f"amount = 1  # {draw(_literal_text)}")
    final = draw(
        st.sampled_from(
            [
                "amount",
                "(amount, 'é')",
                f"(  # {_SPLITLINES_ONLY}{newline}    amount,{newline})",
                f'["{_SPLITLINES_ONLY}",{newline} amount]',
                "amount;",
                "amount;  # suppressed",
            ]
        )
    )
    lines.append(final)
    trailing = draw(st.sampled_from(["", newline]))
    return newline.join(lines) + trailing, {"amount": draw(_portable)}


@settings(max_examples=200)
@given(_cells())
def test_ordinary_override_binds_values_before_the_unchanged_final_expression(
    cell: tuple[str, dict[str, JsonValue]],
) -> None:
    source, values = cell
    code = ordinary_cell_code(source, ("amount",), values)

    authored, overridden = ast.parse(source).body, ast.parse(code).body
    if ends_with_semicolon(source):
        # A suppressed cell displays nothing, so the override follows it.
        kept = overridden[: len(authored)]
    else:
        kept = overridden[-1:]
        authored = authored[-1:]
        assert kept[0].lineno == authored[0].lineno
    assert [ast.dump(node) for node in kept] == [ast.dump(node) for node in authored]
    namespace: dict[str, object] = {}
    exec(code, namespace)
    assert namespace["amount"] == values["amount"]
    assert ends_with_semicolon(code) == ends_with_semicolon(source)
