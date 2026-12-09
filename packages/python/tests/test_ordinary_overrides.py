from __future__ import annotations

import ast

from marimo_export._overrides import ordinary_cell_code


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
