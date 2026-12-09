from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest
from marimo_export.host import ValueMedia, open_host
from marimo_export.host.marimo import MarimoLauncher


@pytest.mark.application
@pytest.mark.asyncio
@pytest.mark.parametrize("dpi", [100, 144])
async def test_matplotlib_png_reads_match_the_hosts_rendered_figure(
    tmp_path: Path, dpi: int
) -> None:
    pytest.importorskip("matplotlib")
    notebook = tmp_path / "chart.py"
    notebook.write_text(
        f"""import marimo

app = marimo.App()


@app.cell
def _():
    import matplotlib.pyplot as plt
    figure, axes = plt.subplots(dpi={dpi})
    axes.plot([1, 2, 3])
    figure
    return axes, figure


if __name__ == "__main__":
    app.run()
""",
        encoding="utf-8",
    )
    async with open_host(notebook, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (book,),
    ):
        await host.start(book)
        await host.run_cells(book)
        snapshot = await host.snapshot(book, kinds=("output", "variable"))
        native = next(f.data["output"]["media"] for f in snapshot if f.kind == "output")
        assert native["mimetype"] == "application/vnd.marimo+mimebundle"
        bundle = json.loads(native["data"])
        native_png = base64.b64decode(
            bundle["image/png"].removeprefix("data:image/png;base64,"), validate=True
        )
        display = bundle["__metadata__"]["image/png"]
        ids = {
            f.data["variable"]["name"]: f.data["variable"]["id"]
            for f in snapshot
            if f.kind == "variable"
        }
        for name in ("figure", "axes"):
            read = await host.read_value(book, ids[name], accept=("image/png",))
            assert isinstance(read.content, ValueMedia)
            assert (read.content.width, read.content.height) == (
                display["width"],
                display["height"],
            )
            assert base64.b64decode(read.content.data, validate=True) == native_png
