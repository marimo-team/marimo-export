from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from marimo_export import ReadSpec
from marimo_export.host import HostClient, HostError, ValueMedia, open_host
from marimo_export.host.marimo import MarimoLauncher
from marimo_export.recorder import record


@pytest_asyncio.fixture
async def json_notebook(tmp_path: Path) -> AsyncIterator[tuple[HostClient, str]]:
    source = tmp_path / "source"
    source.mkdir()
    notebook = source / "values.py"
    notebook.write_text(
        """import marimo

app = marimo.App()


@app.cell
def _():
    metrics = {"id": 9223372036854775809, "samples": [0] * 100_000}
    return (metrics,)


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
        yield host, book


@pytest.mark.application
@pytest.mark.asyncio
async def test_recorded_json_read_preserves_large_integer_digits(
    json_notebook: tuple[HostClient, str], tmp_path: Path
) -> None:
    host, book = json_notebook
    recording = await record(
        host,
        book,
        tmp_path / "recording",
        outputs=(),
        widgets=False,
        reads={"id": ReadSpec("metrics", pointer="/id", accept=("application/json",))},
    )
    assert recording.state().read("id").bytes == b"9223372036854775809"


@pytest.mark.application
@pytest.mark.asyncio
async def test_oversized_json_read_can_retry_with_a_pointer(
    json_notebook: tuple[HostClient, str],
) -> None:
    host, book = json_notebook
    metrics = next(
        frame.data["variable"]["id"]
        for frame in await host.snapshot(book, kinds=("variable",))
        if frame.kind == "variable" and frame.data["variable"]["name"] == "metrics"
    )
    with pytest.raises(HostError) as refused:
        await host.read_value(book, metrics, accept=("application/json",))
    assert refused.value.code == "too-large"
    result = await host.read_value(
        book, metrics, pointer="/samples/99999", accept=("application/json",), max_bytes=1
    )
    assert isinstance(result.content, ValueMedia) and result.content.data == "0"
