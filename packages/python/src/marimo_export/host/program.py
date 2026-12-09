"""The Python source used to read a value through a host scratch execution."""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import cache
from importlib.resources import files


@cache
def read_program_source() -> str:
    """Return standalone Python source defining read_value(namespace, request)."""
    renderer = files("marimo_export").joinpath("values.py").read_text(encoding="utf-8")
    program = files("marimo_export.host").joinpath("_read_program.py").read_text(encoding="utf-8")
    return renderer + "\n" + program


def build_read_code(request: Mapping[str, object]) -> str:
    """Return scratch Python for runtime.execute. Its last expression produces the read result."""
    payload = json.dumps(dict(request), ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return (
        "_export_inputs = globals().copy()\n"
        "_export_module = {'__name__': '__main__'}\n"
        f"exec({read_program_source()!r}, _export_module)\n"
        f"_export_module['read_value'](_export_inputs, _export_module['json'].loads({payload!r}))"
    )
