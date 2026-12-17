"""The built-in adapter for marimo's native notebook mechanisms.

`MarimoAdapter` binds on a marimo host, at priority 0:

| Slot        | Driver                      | Requires                                  |
| ----------- | --------------------------- | ----------------------------------------- |
| `inputs`    | `MarimoWidgetDriver`        | Editor access to a file-backed notebook.  |
| `overrides` | `PythonAstOverrideDriver`   | `notebook.edit`.                          |
| `values`    | `PythonScratchValueReader`  | `runtime.execute`.                        |
| `resources` | `MarimoResourceReader`      | Always bound.                             |

marimo sets controls through its editor page, which opens a notebook by its
file. On an API URL outside `/api/marimo/v1`, without editor access, or for a
notebook the catalog lists without a path, the adapter binds an
`UnsupportedDriver` that names the missing part.

A marimo host is one whose discovery record names it `marimo`, or an unnamed
URL host whose notebook runtime reports a `marimo_version`. An explicitly
named other host is never treated as marimo from its runtime's version, which
can describe an unrelated engine. On any other host the adapter binds no slot.
When the host offers `runtime.execute` or `notebook.edit` and the notebook does
not permit it, the adapter binds a
`DeniedDriver` in that slot. An adapter with a higher priority replaces any
of these slots by binding its own driver.
"""

from __future__ import annotations

import keyword
from collections.abc import Collection, Iterator, Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from marimo_export._json import JsonValue
from marimo_export._overrides import final_expression_bindings, ordinary_cell_code

from ._adapters import (
    AdapterContext,
    DeniedDriver,
    HostDrivers,
    OverridePlan,
    UnsupportedDriver,
)
from ._client import DEFAULT_MEDIA_BYTES, HostError, file_length, read_root
from ._marimo_files import references
from ._marimo_values import PythonScratchValueReader
from ._marimo_widgets import MarimoWidgetChannel, MarimoWidgetDriver

if TYPE_CHECKING:
    from ._client import HostClient, HostEvent


class MarimoResourceReader:
    """Find and read the `public/` and `@file/<length>-<name>` files marimo output references.

    `references` finds those paths in HTML, SVG, CSS, Markdown, JavaScript,
    JSON, and marimo MIME bundles, and resolves a relative URL in a
    `public/` file against that file. `read_file` reads a path from the
    host's origin. With editor access, the read carries the editor
    credential, and a `public/` read names its notebook file.
    """

    def __init__(self, client: HostClient) -> None:
        self.client = client

    def references(self, data: bytes, mimetype: str, *, parent: str | None = None) -> Iterator[str]:
        return references(data, mimetype, parent=parent)

    async def read_file(
        self,
        notebook_id: str | None,
        path: str,
        *,
        max_bytes: int = DEFAULT_MEDIA_BYTES,
        read_timeout: float | None = None,
    ) -> tuple[str, bytes]:
        if type(max_bytes) is not int or not 0 <= max_bytes < 2**53:
            raise ValueError("max_bytes must be a nonnegative safe integer.")
        expected = file_length(path)
        if expected is not None and expected > max_bytes:
            raise HostError("too-large", "The notebook file exceeds the read limit.")
        headers: dict[str, str] = {}
        access = self.client._access
        if access is not None:
            headers["Authorization"] = f"Bearer {access}"
            if expected is None:
                if notebook_id is None:
                    raise ValueError("An editor public file read requires a notebook id.")
                notebook = str(await self.client.notebook_path(notebook_id))
                headers["X-Notebook-Id"] = quote(notebook, safe="")
        return await read_root(
            self.client,
            path,
            headers=headers,
            expected=expected,
            max_bytes=max_bytes,
            read_timeout=read_timeout,
        )


class PythonAstOverrideDriver:
    """Assign overridden Python names before a cell's displayed final expression."""

    snapshot_kinds: tuple[str, ...] = ()

    def plan(self, snapshot: tuple[HostEvent, ...], names: Collection[str]) -> OverridePlan:
        if any(not name.isidentifier() or keyword.iskeyword(name) for name in names):
            raise HostError("invalid-input", "Ordinary inputs must be Python variable names.")
        cells = _rows(snapshot, "cell")
        executions = _rows(snapshot, "execution")
        owners: dict[str, list[str]] = {}
        for variable in _rows(snapshot, "variable").values():
            name = variable.get("name")
            if not isinstance(name, str) or name not in names:
                continue
            execution = executions.get(variable.get("execution_id"))
            cell_id = None if execution is None else execution.get("cell_id")
            if not isinstance(cell_id, str):
                raise HostError("invalid-input", f"No cell defines the input {name!r}.")
            owners.setdefault(cell_id, []).append(name)
        for cell_id, owned in owners.items():
            row = cells.get(cell_id)
            if row is None or not isinstance(row.get("code"), str):
                raise HostError(
                    "invalid-input",
                    f"Cell {cell_id!r} needs visible Python source for an ordinary override.",
                )
            if final_expression_bindings(row["code"]).intersection(owned):
                raise HostError(
                    "invalid-input",
                    f"The final expression in {cell_id!r} assigns an overridden name.",
                )
        return OverridePlan({cell_id: tuple(sorted(owned)) for cell_id, owned in owners.items()})

    def rewrite(
        self, cell_code: str, cell_id: str, plan: OverridePlan, values: Mapping[str, JsonValue]
    ) -> str:
        return ordinary_cell_code(cell_code, plan.cells[cell_id], values)


def _rows(snapshot: tuple[HostEvent, ...], kind: str) -> dict[Any, dict[str, Any]]:
    return {
        row["id"]: row
        for event in snapshot
        if event.kind == kind
        for row in [event.data.get(kind)]
        if isinstance(row, dict)
    }


class MarimoAdapter:
    """Bind marimo's editor kiosk, Python scratch reads, AST overrides, and file reads."""

    name = "marimo"

    def __init__(self, priority: int = 0) -> None:
        self.priority = priority

    def bind(self, context: AdapterContext) -> HostDrivers:
        client = context.client
        if client.name is not None and client.name != "marimo":
            return HostDrivers()
        if client.name is None and context.marimo_version is None:
            return HostDrivers()
        permitted = context.capabilities.permitted
        offered = context.capabilities.offered
        book = context.notebook()
        inputs: MarimoWidgetDriver | UnsupportedDriver | None = None
        if client._root is None:
            inputs = UnsupportedDriver(
                "input controls",
                "marimo sets controls through its editor page, served beside an API URL "
                "that ends in /api/marimo/v1.",
            )
        elif not client.editor_access:
            inputs = UnsupportedDriver(
                "input controls without editor access",
                "Connect with the access token of the host's marimo editor.",
            )
        elif book is not None and book.get("path") is None:
            inputs = UnsupportedDriver(
                "input controls on a notebook without a file",
                "marimo's editor page opens notebooks by file.",
            )
        elif book is not None:
            inputs = MarimoWidgetDriver(context, MarimoWidgetChannel(client))
        values: PythonScratchValueReader | DeniedDriver | None = None
        if "runtime.execute" in permitted:
            values = PythonScratchValueReader(client)
        elif "runtime.execute" in offered:
            values = DeniedDriver("runtime.execute")
        overrides: PythonAstOverrideDriver | DeniedDriver | None = None
        if "notebook.edit" in permitted:
            overrides = PythonAstOverrideDriver()
        elif "notebook.edit" in offered:
            overrides = DeniedDriver("notebook.edit")
        return HostDrivers(
            inputs=inputs,
            overrides=overrides,
            values=values,
            resources=MarimoResourceReader(client),
        )
