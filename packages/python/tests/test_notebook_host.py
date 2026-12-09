from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from host_inputs import set_controls
from marimo_export.host import HostClient, ValueMedia, open_host
from marimo_export.host.marimo import MarimoLauncher


async def _total(host: HostClient, notebook: str) -> int:
    records = await host.snapshot(notebook, kinds=("variable",))
    variable = next(
        event.data["variable"]["id"]
        for event in records
        if event.kind == "variable" and event.data["variable"]["name"] == "result"
    )
    read = await host.read_value(notebook, variable, pointer="/total", accept=("application/json",))
    assert isinstance(read.content, ValueMedia)
    return json.loads(read.content.data)


@pytest.mark.application
@pytest.mark.asyncio
async def test_control_changes_settle_before_reading_the_selected_result(tmp_path: Path) -> None:
    source = tmp_path / "analysis.py"
    source.write_text(
        """import marimo

app = marimo.App()


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    count = mo.ui.slider(1, 5, value=3)
    count
    return (count,)


@app.cell
def _(count):
    result = {"total": count.value * 7}
    result
    return (result,)


if __name__ == "__main__":
    app.run()
""",
        encoding="utf-8",
    )
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (notebook,),
    ):
        await host.start(notebook)
        await host.run_cells(notebook)
        assert await _total(host, notebook) == 21
        for value in (2, 5, 2):
            await set_controls(host, notebook, {"count": value})
            assert await _total(host, notebook) == value * 7
