from __future__ import annotations

import json
import sys
from pathlib import Path

import anyio
import pytest
from marimo_export._diagnostics import cleanup_failures
from marimo_export.host import HostClient, HostError, ValueMedia, open_host
from marimo_export.recorder import ExtensionContext, record
from marimo_export.recorder._states import discover_states, drive_states
from marimo_export.recording import Extension
from marimo_export.spec import StateSpace

_NOTEBOOK = """import marimo
app = marimo.App()


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    count = mo.ui.slider(1, 3, value=2)
    count
    return (count,)


@app.cell
def _():
    scale = 4
    unit = "USD"
    scale
    return scale, unit


@app.cell
def _(count, scale, unit):
    result = [count.value * scale, unit]
    result
    return (result,)


if __name__ == "__main__":
    app.run()
"""


async def _result(host: HostClient, notebook: str):
    frames = await host.snapshot(notebook, kinds=("variable",))
    variable = next(
        event.data["variable"]["id"]
        for event in frames
        if event.kind == "variable" and event.data["variable"]["name"] == "result"
    )
    read = await host.read_value(notebook, variable, accept=("application/json",))
    assert isinstance(read.content, ValueMedia)
    return json.loads(read.content.data)


async def _owner(host: HostClient, notebook: str):
    frames = await host.snapshot(notebook, kinds=("cell",))
    return next(
        event.data["cell"]
        for event in frames
        if event.kind == "cell" and "scale = 4" in (event.data["cell"]["code"] or "")
    )


@pytest.mark.application
@pytest.mark.asyncio
async def test_ordinary_and_widget_states_restore_after_failure(tmp_path: Path) -> None:
    source = tmp_path / "report.py"
    source.write_text(_NOTEBOOK, encoding="utf-8")
    states = StateSpace(
        default_state="base",
        states={"base": {}, "sale": {"count": 1, "scale": 7}, "same": {"count": 1, "scale": 7}},
    )
    async with open_host(source, command=(sys.executable, "-m", "marimo")) as (host, (n,)):
        await host.start(n)
        await host.run_cells(n)
        owner = await _owner(host, n)
        with pytest.raises(RuntimeError, match="capture failed"):
            async with drive_states(host, n, states, ordinary=("scale",)) as driver:
                assert driver.entries == (
                    (("base",), {"count": 2, "scale": 4}),
                    (("sale", "same"), {"count": 1, "scale": 7}),
                )
                await driver.move({"count": 1, "scale": 7})
                assert await _result(host, n) == [7, "USD"]
                raise RuntimeError("capture failed")
        assert await _result(host, n) == [8, "USD"]
        assert (await _owner(host, n))["code"] == owner["code"]
    assert source.read_text(encoding="utf-8") == _NOTEBOOK


@pytest.mark.application
@pytest.mark.asyncio
async def test_cancelling_capture_restores_inputs(tmp_path: Path) -> None:
    source = tmp_path / "report.py"
    source.write_text(_NOTEBOOK, encoding="utf-8")
    states = StateSpace(default_state="high", states={"high": {"scale": 9}})
    async with open_host(source, command=(sys.executable, "-m", "marimo")) as (host, (n,)):
        await host.start(n)
        await host.run_cells(n)
        with anyio.CancelScope() as cancel:
            async with drive_states(host, n, states, ordinary=("scale",)) as driver:
                await driver.move({"scale": 9})
                cancel.cancel()
                await anyio.sleep(0)
        assert await _result(host, n) == [8, "USD"]


@pytest.mark.application
@pytest.mark.asyncio
async def test_discover_states_selects_current_row_and_bounds_the_matrix(tmp_path: Path) -> None:
    source = tmp_path / "report.py"
    source.write_text(_NOTEBOOK, encoding="utf-8")
    async with open_host(source, command=(sys.executable, "-m", "marimo")) as (host, (n,)):
        await host.start(n)
        await host.run_cells(n)
        await host.widgets.set_values(n, {"count": 3}, key=host.new_key())
        states = await discover_states(host, n, max_states=3)
        assert [row["count"] for row in states.states.values()] == [1, 2, 3]
        assert states.states[states.default_state] == {"count": 3}
        with pytest.raises(HostError, match="exceeds the state limit"):
            await discover_states(host, n, max_states=2)


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_failure_preserves_a_concurrent_edit_and_its_primary_error(
    tmp_path: Path,
) -> None:
    source = tmp_path / "report.py"
    source.write_text(_NOTEBOOK, encoding="utf-8")
    states = StateSpace(default_state="high", states={"high": {"scale": 9}})
    async with open_host(source, command=(sys.executable, "-m", "marimo")) as (host, (n,)):
        await host.start(n)
        await host.run_cells(n)
        original = await _owner(host, n)
        replacement = original["code"].replace('"USD"', '"EUR"')
        with pytest.raises(RuntimeError, match="capture failed"):
            async with drive_states(host, n, states, ordinary=("scale",)) as driver:
                await driver.move({"scale": 9})
                modified = await _owner(host, n)
                await host.edit(
                    n,
                    [
                        {
                            "kind": "replace_cell",
                            "base_etag": modified["etag"],
                            "cell": {
                                "id": modified["id"],
                                "code": replacement,
                                "config": modified["config"],
                                "name": modified["name"],
                            },
                        }
                    ],
                )
                raise RuntimeError("capture failed")
        assert (await _owner(host, n))["code"] == replacement


@pytest.mark.asyncio
async def test_borrowed_notebook_refuses_ordinary_inputs_before_submitting_work() -> None:
    states = StateSpace(default_state="base", states={"base": {"scale": 1}})
    async with HostClient("http://127.0.0.1:1/api/marimo/v1", "host") as host:
        with pytest.raises(HostError, match="owned notebook copy"):
            async with drive_states(host, "n", states, ordinary=("scale",)):
                pytest.fail("The recorder acquired an ordinary input on a borrowed notebook.")


@pytest.mark.application
@pytest.mark.asyncio
async def test_author_change_during_recording_survives_restoration(tmp_path: Path) -> None:
    source = tmp_path / "report.py"
    source.write_text(
        _NOTEBOOK.replace(
            "    count\n    return (count,)",
            "    rate = mo.ui.slider(1, 3, value=2)\n    mo.vstack([count, rate])\n"
            "    return count, rate",
        ),
        encoding="utf-8",
    )
    async with open_host(source, command=(sys.executable, "-m", "marimo")) as (host, (n,)):
        await host.start(n)
        await host.run_cells(n)

        async def author_change(_context: ExtensionContext) -> dict[str, Extension]:
            await host.widgets.set_values(n, {"count": 3}, key=host.new_key())
            return {}

        with pytest.raises(HostError) as caught:
            await record(
                host,
                n,
                tmp_path / "publication",
                states=StateSpace(default_state="low", states={"low": {"count": 1, "rate": 1}}),
                extend_state=author_change,
            )
        assert caught.value.code == "conflict"
        assert cleanup_failures(caught.value)
        controls = await host.widgets.discover(n, ("count", "rate"))
        state = await host.widgets.read(n)
        assert {
            control.name: state.values.get(control.object_id, control.initial)
            for control in controls
        } == {"count": 3, "rate": 2}


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_reapplies_requested_values_to_recreated_controls(tmp_path: Path) -> None:
    from marimo_export.recorder import ReadSpec

    source = tmp_path / "choices.py"
    source.write_text(
        """import marimo
app = marimo.App()

@app.cell
def _():
    import marimo as mo
    return (mo,)

@app.cell
def _():
    options = ["a", "b", "c"]
    step = 1
    return options, step

@app.cell
def _(mo, options):
    selected = mo.ui.multiselect(options=options, value=["a"])
    selected
    return (selected,)

@app.cell
def _(mo):
    changes = []
    level = mo.ui.slider(1, 3, value=1, on_change=changes.append)
    level
    return changes, level

@app.cell
def _(selected, step, level, changes):
    summary = [selected.value, step, level.value, list(changes)]
    summary
    return (summary,)
""",
        encoding="utf-8",
    )

    async with open_host(source, command=(sys.executable, "-m", "marimo"), cache_cells=False) as (
        host,
        (n,),
    ):
        await host.start(n)
        await host.run_cells(n)
        await host.widgets.set_values(n, {"selected": ["a", "b"]}, key=host.new_key())
        captured = await record(
            host,
            n,
            tmp_path / "recorded",
            states=StateSpace(
                default_state="full",
                states={
                    "full": {"selected": ["a", "b", "c"], "level": 2},
                    "weekly": {"selected": ["a", "b", "c"], "level": 2, "step": 2},
                    "weekly_pair": {"selected": ["a", "b"], "level": 2, "step": 2},
                },
            ),
            ordinary=("step",),
            reads={"summary": ReadSpec("summary", accept=("application/json",))},
        )
        frames = await host.snapshot(n, kinds=("variable",))
        summary_id = next(
            f.data["variable"]["id"]
            for f in frames
            if f.kind == "variable" and f.data["variable"]["name"] == "summary"
        )
        restored = await host.read_value(n, summary_id, accept=("application/json",))
        assert isinstance(restored.content, ValueMedia)
        assert json.loads(restored.content.data)[:3] == [["a", "b"], 1, 1]

    def summary(state: str):
        return json.loads(captured.media(captured.state(state).reads["summary"].media))

    assert summary("full") == [["a", "b", "c"], 1, 2, [2]]
    assert summary("weekly") == [["a", "b", "c"], 2, 2, [2]]
    assert summary("weekly_pair") == [["a", "b"], 2, 2, [2]]
