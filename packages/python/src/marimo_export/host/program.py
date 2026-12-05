"""The Python source used to read a value through a host scratch execution."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from functools import cache
from importlib.resources import files

from marimo_export.values import Rules, Transform


@cache
def read_program_source() -> str:
    """Return standalone Python source defining read_value(namespace, request)."""
    renderer = files("marimo_export").joinpath("values.py").read_text(encoding="utf-8")
    program = files("marimo_export.host").joinpath("_read_program.py").read_text(encoding="utf-8")
    return renderer + "\n" + program


def build_read_code(
    request: Mapping[str, object], transform: Transform | None = None, rules: Iterable[Rules] = ()
) -> str:
    """Return scratch Python for runtime.execute. Its last expression produces the read result.

    The code carries the sources of ``transform`` and ``rules`` into the read
    program, which applies them where the value lives.
    """
    if transform is not None and not isinstance(transform, Transform):
        raise TypeError("transform must be a Transform.")
    sources = tuple(rules)
    if any(not isinstance(source, Rules) for source in sources):
        raise TypeError("rules must be Rules.")
    for item in (transform, *sources):
        if item is not None and item.language != "python":
            raise ValueError(f"The read program runs Python, not {item.language}.")
    body = {
        **request,
        "transform": None
        if transform is None
        else {
            "source": transform.source,
            "call": transform.call,
            "filename": transform.filename,
        },
        "rules": [{"source": item.source, "filename": item.filename} for item in sources],
    }
    payload = json.dumps(body, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return (
        "_export_inputs = globals().copy()\n"
        "_export_module = {'__name__': '__main__'}\n"
        f"exec({read_program_source()!r}, _export_module)\n"
        f"_export_module['read_value'](_export_inputs, _export_module['json'].loads({payload!r}))"
    )
