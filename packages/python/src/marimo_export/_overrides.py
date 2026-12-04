"""Apply ordinary notebook input overrides while preserving the displayed expression."""

from __future__ import annotations

import ast
import io
import re
import token
import tokenize
from collections.abc import Mapping

from marimo_export._json import JsonValue
from marimo_export.errors import SpecError

_NEWLINE = re.compile(r"\r\n|\r|\n")


def ordinary_cell_code(
    code: str,
    names: tuple[str, ...],
    values: Mapping[str, JsonValue],
) -> str:
    """Apply portable state values before one authored final expression."""

    if not isinstance(code, str):
        raise TypeError("cell code must be a string")
    if not names:
        return code
    assignments: list[str] = []
    for name in names:
        if not isinstance(name, str) or not name.isidentifier():
            raise TypeError("ordinary input names must be Python identifiers")
        try:
            value = values[name]
        except KeyError as error:
            raise ValueError(f"ordinary input {name!r} has no state value") from error
        assignments.append(f"{name} = {python_literal(value)}")
    module = ast.parse(code)
    if ends_with_semicolon(code):
        separator = "" if code.endswith("\n") else "\n"
        return code + separator + "\n".join(assignments) + ";\n"
    if not module.body or not isinstance(module.body[-1], ast.Expr):
        separator = "" if code.endswith("\n") else "\n"
        return code + separator + "\n".join(assignments) + "\n"
    expression = module.body[-1]
    offset = _source_offset(code, expression.lineno, expression.col_offset)
    return code[:offset] + "; ".join(assignments) + "; " + code[offset:]


def ends_with_semicolon(code: str) -> bool:
    try:
        tokens = list(tokenize.tokenize(io.BytesIO(code.strip().encode("utf-8")).readline))
    except (tokenize.TokenError, SyntaxError):
        return code.rstrip().endswith(";")
    ignored = {
        token.ENDMARKER,
        token.NEWLINE,
        tokenize.NL,
        token.COMMENT,
        token.INDENT,
        token.DEDENT,
        token.ENCODING,
    }
    return next(
        (item.string == ";" for item in reversed(tokens) if item.type not in ignored), False
    )


def _source_offset(code: str, lineno: int, byte_column: int) -> int:
    # Python source lines end only at \r\n, \r, or \n. `str.splitlines` also
    # breaks at form feeds and Unicode separators that may appear in literals.
    start = 0
    for _ in range(lineno - 1):
        newline = _NEWLINE.search(code, start)
        assert newline is not None
        start = newline.end()
    prefix = code[start : start + byte_column].encode("utf-8")[:byte_column].decode("utf-8")
    return start + len(prefix)


def final_expression_bindings(code: str) -> frozenset[str]:
    try:
        module = ast.parse(code)
    except SyntaxError as error:
        raise SpecError(
            "an authored cell could not be inspected for state overrides",
            code="notebook_invalid",
        ) from error
    if not module.body or not isinstance(module.body[-1], ast.Expr):
        return frozenset()
    visitor = _NamedExpressionBindings()
    visitor.visit(module.body[-1].value)
    return frozenset(visitor.names)


class _NamedExpressionBindings(ast.NodeVisitor):
    def __init__(self) -> None:
        self.names: set[str] = set()

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        if isinstance(node.target, ast.Name):
            self.names.add(node.target.id)
        self.visit(node.value)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        del node


def python_literal(value: object) -> str:
    if value is None or isinstance(value, (bool, int, float, str)):
        return repr(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(python_literal(item) for item in value) + "]"
    if not isinstance(value, Mapping):
        raise TypeError(f"portable value has unsupported type {type(value).__name__}")
    return (
        "{"
        + ", ".join(f"{key!r}: {python_literal(item)}" for key, item in sorted(value.items()))
        + "}"
    )
