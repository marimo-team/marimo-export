from __future__ import annotations

import ast
import itertools
import json
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from anyio.from_thread import start_blocking_portal
from external_adapters import StudioStyleAdapter
from host_inputs import set_controls, shown_values
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, precondition, rule
from marimo_export import RecordingPlan, record_notebook
from marimo_export._diagnostics import cleanup_failures
from marimo_export._json import JsonValue
from marimo_export.host import (
    HostClient,
    HostError,
    InputDriver,
    InputSnapshot,
    ValueMedia,
    open_host,
    require_driver,
    resolve_drivers,
)
from marimo_export.host.marimo import MarimoLauncher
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


async def _result(host: HostClient, notebook: str, name: str = "result"):
    frames = await host.snapshot(notebook, kinds=("variable",))
    variable = next(
        event.data["variable"]["id"]
        for event in frames
        if event.kind == "variable" and event.data["variable"]["name"] == name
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
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (n,),
    ):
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
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (n,),
    ):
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
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (n,),
    ):
        await host.start(n)
        await host.run_cells(n)
        await set_controls(host, n, {"count": 3})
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
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (n,),
    ):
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
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (n,),
    ):
        await host.start(n)
        await host.run_cells(n)

        async def author_change(_context: ExtensionContext) -> dict[str, Extension]:
            await set_controls(host, n, {"count": 3})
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
        assert await shown_values(host, n, ("count", "rate")) == {"count": 3, "rate": 2}


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_reapplies_requested_values_to_recreated_controls(tmp_path: Path) -> None:
    from marimo_export import ReadSpec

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

    async with open_host(
        source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=False)
    ) as (
        host,
        (n,),
    ):
        await host.start(n)
        await host.run_cells(n)
        await set_controls(host, n, {"selected": ["a", "b"]})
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
        return captured.state(state).read("summary").json()

    assert summary("full") == [["a", "b", "c"], 1, 2, [2]]
    assert summary("weekly") == [["a", "b", "c"], 2, 2, [2]]
    assert summary("weekly_pair") == [["a", "b"], 2, 2, [2]]


def _scaled(*cells: str) -> str:
    """A notebook whose ordinary input `scale` precedes the given cells."""
    body = "\n\n".join(f"@app.cell\n{cell.strip()}\n" for cell in cells)
    return f"""import marimo
app = marimo.App()


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _():
    scale = 4
    scale
    return (scale,)


{body}

if __name__ == "__main__":
    app.run()
"""


async def _held(host: HostClient, notebook: str, name: str) -> JsonValue:
    return (await shown_values(host, notebook, (name,)))[name]


async def _visit_all(host: HostClient, notebook: str, states: StateSpace) -> HostError:
    with pytest.raises(HostError) as caught:
        async with drive_states(host, notebook, states, ordinary=("scale",)) as driver:
            for _, inputs in driver.visits:
                await driver.move(inputs)
    return caught.value


_ZERO = StateSpace(default_state="base", states={"base": {}, "zero": {"scale": 0, "count": 1}})


@pytest.mark.application
@pytest.mark.asyncio
async def test_restoration_reruns_the_cell_of_a_control_a_failed_state_left_undefined(
    tmp_path: Path,
) -> None:
    source = tmp_path / "report.py"
    source.write_text(
        _scaled(
            """
def _(mo, scale):
    assert scale > 0
    count = mo.ui.slider(1, 3, value=2)
    count
    return (count,)
""",
            """
def _(count):
    result = count.value
    result
    return (result,)
""",
        ),
        encoding="utf-8",
    )
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (n,),
    ):
        await host.start(n)
        await host.run_cells(n)
        original = await _owner(host, n)
        failure = await _visit_all(host, n, _ZERO)
        assert failure.code == "run-failed"
        assert cleanup_failures(failure) == ()
        assert (await _owner(host, n))["code"] == original["code"]
        assert (await _held(host, n, "count"), await _result(host, n)) == (2, 2)


@pytest.mark.application
@pytest.mark.asyncio
async def test_restoration_reapplies_a_control_rerun_by_a_failed_state(tmp_path: Path) -> None:
    source = tmp_path / "report.py"
    source.write_text(
        _scaled(
            """
def _(mo, scale):
    _ = scale
    count = mo.ui.slider(1, 3, value=2)
    count
    return (count,)
""",
            """
def _(scale):
    assert scale > 0
    return
""",
            """
def _(count):
    result = count.value
    result
    return (result,)
""",
        ),
        encoding="utf-8",
    )
    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (n,),
    ):
        await host.start(n)
        await host.run_cells(n)
        await set_controls(host, n, {"count": 3})
        failure = await _visit_all(host, n, _ZERO)
        assert failure.code == "run-failed"
        assert cleanup_failures(failure) == ()
        assert (await _held(host, n, "count"), await _result(host, n)) == (3, 3)


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_sets_a_control_built_from_another_requested_control(
    tmp_path: Path,
) -> None:
    from marimo_export import ReadSpec

    source = tmp_path / "report.py"
    source.write_text(
        _scaled(
            """
def _(mo, scale):
    _ = scale
    count = mo.ui.slider(1, 3, value=2)
    count
    return (count,)
""",
            """
def _(mo, count):
    rate = mo.ui.slider(1, 3, value=count.value)
    rate
    return (rate,)
""",
            """
def _(scale, count, rate):
    result = [scale, count.value, rate.value]
    result
    return (result,)
""",
        ),
        encoding="utf-8",
    )
    rows: dict[str, dict[str, JsonValue]] = {
        "x": {"scale": 7, "count": 1, "rate": 3},
        "base": {},
        "y": {"scale": 9, "count": 3, "rate": 1},
        "z": {"scale": 4, "count": 3, "rate": 2},
        "w": {"scale": 4, "count": 1, "rate": 1},
    }
    async with open_host(
        source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=False)
    ) as (
        host,
        (n,),
    ):
        await host.start(n)
        await host.run_cells(n)
        await set_controls(host, n, {"count": 3})
        captured = await record(
            host,
            n,
            tmp_path / "recorded",
            states=StateSpace(default_state="base", states=rows),
            ordinary=("scale",),
            reads={"result": ReadSpec("result", accept=("application/json",))},
        )
        assert await _result(host, n) == [4, 3, 3]
    for name, row in rows.items():
        inputs = {"scale": 4, "count": 3, "rate": 3, **row}
        result = captured.state(name).read("result").json()
        assert result == [inputs["scale"], inputs["count"], inputs["rate"]]


_RATE = """import marimo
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
def _(mo, count):
    rate = mo.ui.slider(1, 3, value=count.value)
    rate
    return (rate,)


@app.cell
def _(count, rate):
    result = [count.value, rate.value]
    result
    return (result,)


if __name__ == "__main__":
    app.run()
"""


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_takes_the_baseline_of_a_rerun_control_from_python(
    tmp_path: Path,
) -> None:
    from marimo_export import ReadSpec

    source = tmp_path / "report.py"
    source.write_text(_RATE, encoding="utf-8")
    async with open_host(
        source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=False)
    ) as (
        host,
        (n,),
    ):
        await host.start(n)
        await host.run_cells(n)
        await set_controls(host, n, {"rate": 1})
        # Moving `count` recreates `rate` at 3 while its frontend still shows 1.
        await set_controls(host, n, {"count": 3})
        discovered = await discover_states(host, n, names=("count", "rate"))
        assert discovered.states[discovered.default_state] == {"count": 3, "rate": 3}
        captured = await record(
            host,
            n,
            tmp_path / "recorded",
            states=StateSpace(
                default_state="base", states={"base": {}, "low": {"count": 1, "rate": 1}}
            ),
            reads={"result": ReadSpec("result", accept=("application/json",))},
        )
        assert await _result(host, n) == [3, 3]
    base = captured.state("base")
    assert dict(captured.states[0].inputs) == {"count": 3, "rate": 3}
    assert base.read("result").json() == [3, 3]


@pytest.mark.application
@pytest.mark.asyncio
async def test_restoration_returns_an_undeclared_control_rebuilt_by_a_state(
    tmp_path: Path,
) -> None:
    source = tmp_path / "report.py"
    source.write_text(_RATE, encoding="utf-8")
    async with open_host(
        source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=False)
    ) as (
        host,
        (n,),
    ):
        await host.start(n)
        await host.run_cells(n)
        await set_controls(host, n, {"rate": 3})
        await record(
            host,
            n,
            tmp_path / "recorded",
            states=StateSpace(default_state="base", states={"base": {}, "low": {"count": 1}}),
        )
        assert await _result(host, n) == [2, 3]
        assert await _held(host, n, "rate") == 3


_VIEW = """import marimo
app = marimo.App()


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    arr = mo.ui.array([mo.ui.slider(0, 3, value=1), mo.ui.slider(0, 3, value=1)])
    arr
    return (arr,)


@app.cell
def _(arr):
    s = arr[0]
    s
    return (s,)


@app.cell
def _(mo):
    t = mo.ui.slider(0, 3, value=0)
    t
    return (t,)


@app.cell
def _(arr, s, t):
    result = [arr.value, s.value, t.value]
    result
    return (result,)


if __name__ == "__main__":
    app.run()
"""


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_reads_the_value_a_view_control_holds(tmp_path: Path) -> None:
    from marimo_export import ReadSpec

    source = tmp_path / "report.py"
    source.write_text(_VIEW, encoding="utf-8")
    async with open_host(
        source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=False)
    ) as (
        host,
        (n,),
    ):
        await host.start(n)
        await host.run_cells(n)
        # A write through the view sets its parent and reruns the cell of `s`,
        # whose HTML still shows 1, so the write cannot confirm itself.
        with pytest.raises(HostError, match="'s' was replaced"):
            await set_controls(host, n, {"s": 3})
        discovered = await discover_states(host, n, names=("s",))
        assert discovered.states[discovered.default_state] == {"s": 3}
        captured = await record(
            host,
            n,
            tmp_path / "recorded",
            states=StateSpace(default_state="base", states={"base": {}, "x": {"s": 3, "t": 2}}),
            reads={"result": ReadSpec("result", accept=("application/json",))},
        )
        assert await _result(host, n) == [[3, 1], 3, 0]
    assert dict(captured.states[0].inputs) == {"s": 3, "t": 0}
    x = captured.state("x")
    assert x.read("result").json() == [[3, 1], 3, 2]


def _labelled(control: str) -> str:
    """A notebook whose `choice` maps label "a" to "b" and is rebuilt when `k` moves."""
    return f"""import marimo
app = marimo.App()


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    k = mo.ui.slider(0, 3, value=0)
    k
    return (k,)


@app.cell
def _(mo, k):
    _ = k.value
    choice = mo.ui.{control}(options={{"a": "b", "b": "a"}}, value="a")
    choice
    return (choice,)


@app.cell
def _(choice, k):
    result = [choice.value, k.value]
    result
    return (result,)


if __name__ == "__main__":
    app.run()
"""


async def _rebuilt_choice(host: HostClient, notebook: str, label: JsonValue) -> None:
    await host.start(notebook)
    await host.run_cells(notebook)
    await set_controls(host, notebook, {"choice": label})
    # Moving `k` recreates `choice` at label "a" while its frontend keeps the label set.
    await set_controls(host, notebook, {"k": 1})


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_takes_a_label_mapped_dropdown_baseline_from_its_selected_key(
    tmp_path: Path,
) -> None:
    source = tmp_path / "report.py"
    source.write_text(_labelled("dropdown"), encoding="utf-8")
    async with open_host(
        source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=False)
    ) as (
        host,
        (n,),
    ):
        await _rebuilt_choice(host, n, ["b"])
        assert await _result(host, n) == ["b", 1]
        captured = await record(
            host,
            n,
            tmp_path / "recorded",
            states=StateSpace(
                default_state="base", states={"base": {}, "x": {"k": 2, "choice": ["b"]}}
            ),
        )
        assert await _result(host, n) == ["b", 1]
    assert dict(captured.states[0].inputs) == {"choice": ("a",), "k": 1}


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_refuses_a_declared_radio_whose_value_cannot_be_determined(
    tmp_path: Path,
) -> None:
    source = tmp_path / "report.py"
    source.write_text(_labelled("radio"), encoding="utf-8")
    async with open_host(
        source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=False)
    ) as (
        host,
        (n,),
    ):
        await _rebuilt_choice(host, n, "b")
        with pytest.raises(HostError) as caught:
            await record(
                host,
                n,
                tmp_path / "recorded",
                states=StateSpace(default_state="base", states={"base": {"choice": "a"}}),
            )
        assert await _result(host, n) == ["b", 1]
    assert "'choice'" in str(caught.value) and "Set the control once" in str(caught.value)


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_leaves_an_undeclared_radio_whose_value_cannot_be_determined(
    tmp_path: Path,
) -> None:
    source = tmp_path / "report.py"
    source.write_text(_labelled("radio"), encoding="utf-8")
    async with open_host(
        source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=False)
    ) as (
        host,
        (n,),
    ):
        await _rebuilt_choice(host, n, "b")
        await record(
            host,
            n,
            tmp_path / "recorded",
            states=StateSpace(default_state="base", states={"base": {}, "x": {"k": 2}}),
        )
        assert await _result(host, n) == ["b", 1]


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_tracks_an_undeclared_dropdown_of_objects(tmp_path: Path) -> None:
    source = tmp_path / "report.py"
    source.write_text(
        _labelled("dropdown")
        .replace(
            'options={"a": "b", "b": "a"}, value="a"', 'options={"a": len, "b": abs}, value="a"'
        )
        .replace("result = [choice.value, k.value]", "result = [choice.value.__name__, k.value]"),
        encoding="utf-8",
    )
    async with open_host(
        source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=False)
    ) as (
        host,
        (n,),
    ):
        await _rebuilt_choice(host, n, ["b"])
        await record(
            host,
            n,
            tmp_path / "recorded",
            states=StateSpace(default_state="base", states={"base": {}, "x": {"k": 2}}),
        )
        assert await _result(host, n) == ["len", 1]


def _window_notebook(folder: Path) -> tuple[Path, Path]:
    log = folder / "runs.log"
    source = folder / "window.py"
    source.write_text(
        f"""import marimo
app = marimo.App()


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    days = mo.ui.slider(1, 30, value=7)
    days
    return (days,)


@app.cell
def _(days):
    with open({str(log)!r}, "a", encoding="utf-8") as _log:
        _log.write(f"{{days.value}}\\n")
    summary = days.value
    return (summary,)
""",
        encoding="utf-8",
    )
    return source, log


# `a_month` sorts before the default `z_week`, which equals the baseline.
_WINDOWS = RecordingPlan(
    states=StateSpace(default_state="z_week", states={"a_month": {"days": 30}, "z_week": {}})
)


@pytest.mark.application
@pytest.mark.asyncio
async def test_record_notebook_runs_each_distinct_state_once(tmp_path: Path) -> None:
    source, log = _window_notebook(tmp_path)
    await record_notebook(
        source,
        tmp_path / "recorded",
        plan=_WINDOWS,
        launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=False),
    )
    assert log.read_text(encoding="utf-8").split() == ["7", "30"]


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_keeps_state_space_order_when_the_baseline_sorts_last(
    tmp_path: Path,
) -> None:
    source, _ = _window_notebook(tmp_path)
    recording = await record_notebook(
        source,
        tmp_path / "recorded",
        plan=_WINDOWS,
        launcher=MarimoLauncher((sys.executable, "-m", "marimo")),
    )
    assert [(entry.names, entry.inputs) for entry in recording.states] == [
        (("a_month",), {"days": 30}),
        (("z_week",), {"days": 7}),
    ]
    assert recording.default_state == "z_week"


# A host reports absolute native paths, which carry a drive on Windows.
_ROOT = Path("/work").resolve()
_OPERATIONS = [
    "notebook.edit",
    "runtime.run",
    "studio.variable.read",
    "studio.widget.read",
    "studio.widget.send",
]
_CONFIRM = frozenset({"runtime", "run", "variable"})
_SEND = "notebooks/n/runtime/studio/widgets/send"
_WRITES = frozenset({"notebooks/n/edits", "notebooks/n/runtime/runs", _SEND})
_BUILT_FROM = {"b": "a", "u": "c"}
# A dropdown `m` and a radio `r` whose option labels select swapped values. A
# write to `a` reruns their cells, which recreates them at their constructor values.
_KINDS = {"m": "dropdown", "r": "radio"}
_LABELS = {"a": "b", "b": "a"}


@dataclass
class _Slider:
    """A control bound to a variable, and who set its current value.

    `python`, `initial`, and `frontend` hold values in the frontend's format.
    """

    name: str
    python: Any
    initial: Any
    execution: str
    frontend: Any = None
    update: int = 0
    defined: bool = True
    writer: str | None = None
    uncertain: bool = False
    recorded: bool = False
    window: bool = False

    @property
    def variable_id(self) -> str:
        return f"{self.execution}-variable-{self.name}"

    @property
    def shown(self) -> Any:
        return self.initial if self.frontend is None else self.frontend


@dataclass
class _Cell:
    """The cell `s = ...` that defines the ordinary input `s`."""

    code: str
    execution: str = ""
    etag: int = 0
    ran: str = ""
    value: int = 0
    writer: str | None = None
    recorded: bool = False


class _ScopedNotebook:
    """A scoped host notebook that follows a marimo kernel.

    `b` is constructed with `value=a.value`, and `u` with `value=c.value`.
    With an ordinary input, the cell `s = ...` defines `s`, the cell
    `assert s != 3; d = mo.ui.slider(value=s)` defines `d`, and a further
    cell asserts `s != 2`. `frontends` gives controls that start recreated
    with a stale frontend value.

    As in marimo, each execution has a new ID and a variable ID names its
    execution. A widget write sets every value it carries and then reruns
    the cells that read those controls, even for an unchanged value. A rerun
    control keeps its frontend object ID and retained frontend value while
    Python holds its constructor value. A cell that raises leaves its
    controls undefined and fails the run.

    `faults` maps a request index to the failure of that request. The
    recorder's attribution window opens when the host may have accepted
    its run or widget write. It closes once the recorder reads the variable
    records, then the widget state, outside a widget write's confirmation.
    """

    def __init__(
        self,
        baseline: Mapping[str, Any],
        ordinary: int | None = None,
        frontends: Mapping[str, Any] | None = None,
        view: int | None = None,
    ) -> None:
        self.serial = 0
        self.cell: _Cell | None = None
        if ordinary is not None:
            self.cell = _Cell(f"s = {ordinary}")
            self._execute()
        self.controls: dict[str, _Slider] = {}
        for name, value in baseline.items():
            initial = value
            if name in _BUILT_FROM:
                initial = baseline[_BUILT_FROM[name]]
            elif name == "d" and ordinary is not None:
                initial = ordinary
            elif name == "v":
                # A view keeps the constructor value of its parent's element.
                assert view is not None
                initial = view
            elif name in _KINDS:
                initial = ["a"] if _KINDS[name] == "dropdown" else "a"
            control = _Slider(name, value, initial, self._execution())
            if name == "v":
                if frontends and name in frontends:
                    control.frontend = frontends[name]
            elif frontends and name in frontends:
                # A client set this control, then a rerun recreated it at its
                # constructor value while the frontend kept the set value.
                assert value == initial
                control.frontend = frontends[name]
            elif value != initial:
                # A client set this control before recording.
                control.frontend, control.update = value, 1
            self.controls[name] = control
        self.document = 0
        self.requests = 0
        self.writes = 0
        self.faults: dict[int, str] = {}
        self.trap: Callable[[str], str | None] | None = None
        self.cancel: Callable[[], None] | None = None
        self.runs: dict[str, str] = {}
        self.restoring = False
        self.restored: set[str] = set()
        self.rebuilt: set[str] = set()
        self.restore_faults: list[int] = []
        self.cell_restore: int | None = None
        self.unknowable: set[str] = set()
        # Writes the runtime ignores, as a scoped host reports them.
        self.rejects: set[tuple[str, int]] = set()
        # The largest value each control's slider accepts.
        self.stops: dict[str, int] = {}
        # Whether the cell that builds `d` skips it for `s = 3` instead of raising.
        self.optional = False
        # Controls whose value the host refuses to read, and whether it grants any.
        self.unreadable: set[str] = set()
        self.grants_reads = True
        # Value reads that fail with a server error before the host serves one.
        self.failing_reads = 0
        # Replies to writes the host accepted, by idempotency key.
        self.receipts: dict[str, tuple[bytes, int, dict[str, object]]] = {}
        self.unobserved = False
        self.snapshotted = False
        self.observed = False
        self.confirming: set[str] = set()
        self.returning = False

    def _execution(self) -> str:
        self.serial += 1
        return f"x{self.serial}"

    def _own(self, control: _Slider, writer: str, uncertain: bool) -> None:
        control.writer, control.uncertain = writer, uncertain
        control.recorded |= writer == "recorder"

    def _rebuild(self, name: str, value: Any, writer: str, uncertain: bool) -> None:
        control = self.controls[name]
        control.execution = self._execution()
        control.update = 0
        control.defined = value is not None
        if value is not None:
            control.python = value
            if name != "v":
                control.initial = value
        if self.restoring:
            self.rebuilt.add(name)
            return
        if writer == "author" and self.unobserved:
            control.window = True
        self._own(control, writer, uncertain)

    def set_values(
        self, values: Mapping[str, Any], writer: str, *, uncertain: bool = False
    ) -> None:
        for name, value in values.items():
            control = self.controls[name]
            if any(rejected == (name, value) for rejected in self.rejects):
                continue
            control.frontend = value
            if name == "v" and self.restoring:
                self.restored.add(name)
            if not control.defined or name == "v":
                continue
            control.python = value
            control.update += 1
            if self.restoring:
                self.restored.add(name)
            else:
                self._own(control, writer, uncertain)
        for built, source in _BUILT_FROM.items():
            upstream = self.controls.get(source)
            if source in values and built in self.controls and upstream and upstream.defined:
                self._rebuild(built, upstream.python, writer, uncertain)
        if "a" in values:
            for name in _KINDS:
                if name in self.controls:
                    self._rebuild(name, self.controls[name].initial, writer, uncertain)
        if "v" in values and ("v", values["v"]) not in self.rejects:
            self.write_parent(values["v"], writer, uncertain=uncertain)

    def write_parent(self, value: int, writer: str, *, uncertain: bool = False) -> None:
        """Set the parent element of the view `v`, which reruns the cell that defines `v`."""
        self._rebuild("v", value, writer, uncertain)

    def edit_cell(self, code: str, writer: str) -> None:
        assert self.cell is not None
        self.cell.code = code
        self.cell.etag += 1
        self.document += 1
        if self.restoring:
            self.restored.add("s")
        else:
            self.cell.writer = writer
            self.cell.recorded |= writer == "recorder"

    def run_cell(self, writer: str) -> str:
        assert self.cell is not None
        self._execute()
        value = self.cell.value
        if "d" in self.controls:
            self._rebuild("d", None if value == 3 else value, writer, False)
        return "failed" if value == 2 or (value == 3 and not self.optional) else "succeeded"

    def _execute(self) -> None:
        assert self.cell is not None
        last = ast.parse(self.cell.code).body[-1]
        assert isinstance(last, ast.Assign)
        value = ast.literal_eval(last.value)
        assert isinstance(value, int)
        self.cell.ran, self.cell.value = self.cell.code, value
        self.cell.execution = self._execution()

    def _uncertain(self, names: Iterable[str]) -> None:
        if self.restoring:
            self.unknowable.update(names)
            return
        for name in names:
            self.controls[name].writer = "recorder"
            self.controls[name].uncertain = self.controls[name].recorded = True

    def _open(self) -> None:
        self.unobserved, self.snapshotted, self.observed = True, False, False

    def step(self) -> None:
        """End the current recorder call before another client acts."""
        if self.observed:
            self.observed = self.unobserved = False
        if self.returning:
            self.returning = False
            self.confirming.clear()

    def _cell_records(self) -> list[tuple[str, Mapping[str, object]]]:
        assert self.cell is not None
        execution = self.cell.execution
        return [
            (
                "cell",
                {
                    "id": "cs",
                    "name": "_",
                    "config": {},
                    "code": self.cell.code,
                    "code_fingerprint": self.cell.code,
                    "etag": f"e{self.cell.etag}",
                },
            ),
            (
                "execution",
                {
                    "id": execution,
                    "cell_id": "cs",
                    "runtime_id": "r",
                    "code_fingerprint": self.cell.ran,
                    "state": {"status": "completed", "outcome": {"kind": "succeeded"}},
                },
            ),
            (
                "variable",
                {
                    "id": f"{execution}-variable-s",
                    "name": "s",
                    "execution_id": execution,
                    "revision": {"execution_id": execution, "update": 0},
                },
            ),
        ]

    def _variable(self, control: _Slider) -> dict[str, object]:
        return {
            "id": control.variable_id,
            "name": control.name,
            "type": _KINDS.get(control.name, "slider"),
            "revision": {"execution_id": control.execution, "update": control.update},
        }

    async def reply(self, request: httpx.Request) -> httpx.Response:
        route = request.url.path.removeprefix("/api/marimo/v1/")
        index = self.requests
        self.requests += 1
        kinds = set(request.url.params.get("kinds", "").split(","))
        write = request.method == "POST" and route in _WRITES
        confirm = route == "notebooks/n/events" and kinds == _CONFIRM
        if self.observed and not confirm:
            self.observed = self.unobserved = False
        # A further write round checks the catalog before it sends.
        if self.returning and route != "events":
            self.returning = False
            if route != _SEND:
                self.confirming.clear()
        if write:
            self.writes += 1
        if (
            self.restoring
            and kinds == {"document", "runtime", "cell"}
            and self.cell_restore is None
        ):
            self.cell_restore = index
        fault = self.faults.pop(index, None)
        if fault is None and self.trap is not None:
            fault = self.trap(route)
        if fault == "cancel" and (write or self.cancel is None):
            fault = None
        if fault is not None:
            self.observed = False
            if self.restoring:
                self.restore_faults.append(index)
            if fault != "cancel":
                # A cancelled caller still waits for its write's confirmation.
                self._uncertain(self.confirming)
                self.confirming.clear()
            if write and route != "notebooks/n/edits" and fault in ("error", "lost"):
                # The client cannot rule out that the host accepted this work.
                self._open()
                if route == _SEND:
                    self._uncertain(
                        name.removeprefix("o-") for name in json.loads(request.content)["values"]
                    )
        if fault == "error" or (fault == "refused" and not write):
            return httpx.Response(503, json={})
        if fault == "refused":
            return httpx.Response(409, json={})
        key = request.headers.get("Idempotency-Key")
        receipt = self.receipts.get(key) if write and key else None
        if receipt is not None:
            # As marimo does, a repeated key answers with the accepted reply.
            body, status, data = receipt
            response = httpx.Response(status if body == request.content else 409, json=data)
        else:
            response = self._handle(request, route, kinds, uncertain=fault == "lost")
            if write and key and response.is_success:
                self.receipts[key] = (request.content, response.status_code, response.json())
        if fault == "lost":
            raise httpx.ReadError("The response was lost.", request=request)
        if fault == "cancel":
            assert self.cancel is not None
            self.cancel()
            # The caller's cancellation takes effect while this request is in flight.
            await anyio.lowlevel.checkpoint()
        if response.is_success:
            self._track(route, kinds, confirm=confirm)
        return response

    def _track(self, route: str, kinds: set[str], *, confirm: bool) -> None:
        if confirm and self.confirming:
            self.returning = True
        if not self.unobserved:
            return
        if confirm:
            # A widget write's own confirmation reads only the controls it wrote.
            self.observed = False
        elif route == "notebooks/n/events" and "variable" in kinds:
            # Variable records carry every binding's execution and revision.
            self.snapshotted = True
        elif route == "notebooks/n/runtime/studio/widgets":
            self.observed = self.snapshotted

    def _handle(
        self, request: httpx.Request, route: str, kinds: set[str], *, uncertain: bool
    ) -> httpx.Response:
        runtime = {
            "id": "r",
            "notebook_id": "n",
            "marimo_version": "0.26.0",
            "state": {"status": "ready"},
        }
        if route == "events":
            return _stream(
                ("host", {"operations": _OPERATIONS}),
                ("project", {"id": "p", "root": str(_ROOT)}),
                (
                    "notebook",
                    {"id": "n", "project_id": "p", "path": "n.py", "operations": _OPERATIONS},
                ),
            )
        if route == "notebooks/n/events":
            records: list[tuple[str, Mapping[str, object]]] = []
            if "document" in kinds:
                document = {"etag": f"d{self.document}", "order_etag": "o", "app_config_etag": "c"}
                records.append(("document", document))
            if "runtime" in kinds:
                records.append(("runtime", runtime))
            if "variable" in kinds:
                records.extend(
                    ("variable", self._variable(c)) for c in self.controls.values() if c.defined
                )
            if self.cell is not None:
                records.extend(row for row in self._cell_records() if row[0] in kinds)
            if "run_id" in request.url.params:
                run_id = request.url.params["run_id"]
                outcome = {"kind": self.runs.get(run_id, "succeeded")}
                state = {"status": "completed", "outcome": outcome}
                records.append(("run", {"id": run_id, "runtime_id": "r", "state": state}))
            return _stream(*records)
        if route == "notebooks/n/runtime/runs":
            return self._run(request)
        if route.startswith("notebooks/n/runtime/runs/"):
            return httpx.Response(200, json={})
        if route.startswith("notebooks/n/studio/variables/"):
            return self._read(route.split("/")[4], request.url.params.get("pointer", ""))
        if route == "notebooks/n/runtime/studio/widgets":
            values = {
                f"o-{c.name}": c.frontend for c in self.controls.values() if c.frontend is not None
            }
            return httpx.Response(200, json={"runtime_id": "r", "values": values, "models": []})
        body = json.loads(request.content)
        if route == "notebooks/n/edits":
            assert self.cell is not None
            (change,) = body["changes"]
            if change["base_etag"] != f"e{self.cell.etag}":
                return httpx.Response(409, json={})
            self.edit_cell(change["cell"]["code"], "recorder")
            return httpx.Response(
                202,
                json={
                    "document": {"etag": f"d{self.document}"},
                    "cells": {"cs": {"etag": f"e{self.cell.etag}"}},
                },
            )
        assert route == _SEND
        values = {name.removeprefix("o-"): value for name, value in body["values"].items()}
        self._open()
        self.set_values(values, "recorder", uncertain=uncertain)
        if "v" in values:
            # Each write to a view reruns its cell, so the write never confirms.
            self._uncertain(values)
        elif not uncertain:
            self.confirming.update(values)
        return httpx.Response(202, json=runtime)

    def _run(self, request: httpx.Request) -> httpx.Response:
        assert self.cell is not None
        (selected,) = json.loads(request.content)["cells"]
        if selected["etag"] != f"e{self.cell.etag}":
            return httpx.Response(409, json={})
        self._open()
        run_id = f"run{self.serial}"
        self.runs[run_id] = self.run_cell("recorder")
        return httpx.Response(202, json={"id": run_id, "runtime_id": "r", "state": {}})

    def _read(self, variable_id: str, pointer: str) -> httpx.Response:
        if self.cell is not None and variable_id == f"{self.cell.execution}-variable-s":
            revision = {"execution_id": self.cell.execution, "update": 0}
            media = {"mimetype": "application/json", "data": str(self.cell.value)}
        else:
            control = next(
                (c for c in self.controls.values() if c.defined and c.variable_id == variable_id),
                None,
            )
            if control is None:
                return httpx.Response(404, json={})
            revision = self._variable(control)["revision"]
            if pointer:
                if self.failing_reads:
                    self.failing_reads -= 1
                    return httpx.Response(503, json={})
                if not self.grants_reads or control.name in self.unreadable:
                    # The problem a Studio view returns for a value it does not declare.
                    return httpx.Response(
                        403,
                        headers={"Content-Type": "application/problem+json"},
                        json={
                            "type": "urn:marimo:problem:forbidden",
                            "title": "Forbidden",
                            "status": 403,
                        },
                    )
                kind = _KINDS.get(control.name)
                if kind == "dropdown":
                    key = control.python[0] if control.python else None
                    label = _LABELS.get(key) if key is not None else None
                    value = {"/selected_key": key, "/value": label}[pointer]
                elif kind == "radio":
                    value = {"/value": _LABELS[control.python]}[pointer]
                else:
                    value = {"/value": control.python}[pointer]
                media = {"mimetype": "application/json", "data": json.dumps(value)}
                return httpx.Response(
                    200,
                    json={
                        "variable_id": variable_id,
                        "revision": revision,
                        "value": {"kind": "media", "media": media},
                    },
                )
            kind = _KINDS.get(control.name, "slider")
            if kind == "slider":
                attributes = (
                    f'data-initial-value="{control.initial}" data-start="0" '
                    f'data-stop="{self.stops.get(control.name, 3)}" data-step="1"'
                )
            else:
                attributes = (
                    f"data-initial-value='{json.dumps(control.initial)}' "
                    f"data-options='{json.dumps(sorted(_LABELS))}'"
                )
            html = (
                f'<marimo-ui-element object-id="o-{control.name}">'
                f"<marimo-{kind} {attributes}></marimo-{kind}></marimo-ui-element>"
            )
            media = {"mimetype": "text/html", "data": html}
        return httpx.Response(
            200,
            json={
                "variable_id": variable_id,
                "revision": revision,
                "value": {"kind": "media", "media": media},
            },
        )


def _stream(*records: tuple[str, Mapping[str, object]]) -> httpx.Response:
    data = "".join(f"event: {kind}\ndata: {json.dumps({kind: row})}\n\n" for kind, row in records)
    return httpx.Response(
        200,
        headers={"Content-Type": "text/event-stream"},
        content=data + "event: ready\ndata: {}\n\n",
    )


_value = st.integers(0, 3)


class ControlRestorationMachine(RuleBasedStateMachine):
    """Restoration returns the recorder's inputs and leaves the author's alone.

    The state space can declare the ordinary input `s`. A state with `s = 2`
    fails a downstream cell, and `s = 3` fails the cell that defines `d`.
    Any host request can fail, lose its response, or cancel the caller.
    With `restore=False` the driver sends nothing on exit and the inputs
    keep the values the last state and the author left.
    """

    def __init__(self) -> None:
        super().__init__()
        self.portal_context = start_blocking_portal()
        self.portal = self.portal_context.__enter__()
        self.driving = None
        self.failed = False
        self.primary: RuntimeError | None = None
        self.applied: dict[str, int] | None = None

    @initialize(
        a=_value,
        b=_value,
        c=_value,
        d=_value,
        u=_value,
        stale=st.dictionaries(st.sampled_from(["b", "d", "u", "v"]), _value),
        view=st.none() | st.tuples(_value, _value, st.booleans()),
        s=st.none() | st.integers(0, 1),
        restore=st.booleans(),
        reads=st.booleans(),
    )
    def open_driver(
        self,
        a: int,
        b: int,
        c: int,
        d: int,
        u: int,
        stale: dict[str, int],
        view: tuple[int, int, bool] | None,
        s: int | None,
        restore: bool,
        reads: bool,
    ) -> None:
        # `reads` says whether the host grants value reads. `view` gives the value
        # of the parent element that `v` views, the constructor value of that
        # element, and whether the states declare `v`.
        # A stale control holds its constructor value in Python.
        stale = {
            name: value
            for name, value in stale.items()
            if (name != "d" or s is not None) and (name != "v" or view is not None)
        }
        sources = {**_BUILT_FROM, "d": "s"}
        values = {"a": a, "b": b, "c": c, "d": d, "u": u}
        if s is not None:
            values["s"] = s
        self.baseline = {
            name: values[sources[name]] if name in stale else values[name]
            for name in ("a", "b", "c", "d", "u")
        }
        self.declared = ["a", "b", "c", "d"]
        if view is not None:
            self.baseline["v"] = view[0]
            if view[2]:
                self.declared.append("v")
        self.ordinary = s
        self.restore = restore
        self.notebook = _ScopedNotebook(
            self.baseline, s, stale, view=None if view is None else view[1]
        )
        self.notebook.grants_reads = self.reads = reads
        self.shown = {name: control.shown for name, control in self.notebook.controls.items()}
        # Without a value read, a never-set control is recorded at its constructor
        # value when its frontend shows that value, and is undetermined otherwise.
        recorded: dict[str, JsonValue] = {}
        undetermined = set()
        for name, control in self.notebook.controls.items():
            if reads or control.update:
                recorded[name] = control.python
            elif control.shown == control.initial:
                recorded[name] = control.initial
            else:
                undetermined.add(name)
        self.untracked = undetermined - set(self.declared)
        self.host = _OwnedHost(
            "http://localhost/api/marimo/v1",
            "host",
            transport=httpx.MockTransport(self.notebook.reply),
        )
        row: dict[str, JsonValue] = {name: self.baseline[name] for name in self.declared}
        if s is not None:
            row["s"] = s
        # The empty row takes every declared input from the baseline.
        states = StateSpace(default_state="base", states={"base": {}, "declare": row})
        self.driving = self.portal.wrap_async_context_manager(
            drive_states(
                self.host, "n", states, ordinary=() if s is None else ("s",), restore=restore
            )
        )
        if undetermined & set(self.declared):
            with pytest.raises(HostError, match="cannot be determined"):
                self.driving.__enter__()
            self.driving, self.failed = None, True
            return
        self.driver = self.driving.__enter__()
        # The baseline of each input is the value Python holds, as far as the host lets
        # the recorder read it.
        base: dict[str, JsonValue] = {name: recorded[name] for name in self.declared}
        if s is not None:
            base["s"] = s
        entries = ((("base", "declare"), row),)
        if base != row:
            entries = ((("base",), base), (("declare",), row))
        assert self.driver.entries == entries, "the baseline differs from Python"

    @precondition(lambda self: not self.failed)
    @rule(a=_value, b=_value, c=st.sampled_from([0, 1, 2, 3, 9]), d=_value, v=_value, s=_value)
    def recorder_moves(self, a: int, b: int, c: int, d: int, v: int, s: int) -> None:
        self.notebook.step()
        drawn = {"a": a, "b": b, "c": c, "d": d, "v": v}
        vector: dict[str, JsonValue] = {name: drawn[name] for name in self.declared}
        if self.ordinary is not None:
            vector["s"] = s

        async def move() -> bool:
            with anyio.CancelScope() as scope:
                self.notebook.cancel = scope.cancel
                try:
                    await self.driver.move(vector)
                finally:
                    self.notebook.cancel = None
            return not scope.cancelled_caught

        try:
            moved = self.portal.call(move)
        except HostError:
            moved = False
        self.failed = not moved
        self.applied = {name: drawn[name] for name in self.declared} if moved else None

    @precondition(lambda self: "v" in self.baseline)
    @rule(value=_value)
    def author_writes_the_parent_of_the_view(self, value: int) -> None:
        self.notebook.step()
        self.notebook.write_parent(value, "author")
        self.applied = None

    @rule(name=st.sampled_from(["a", "b", "c", "d", "u", "v"]), value=_value)
    def author_sets(self, name: str, value: int) -> None:
        self.notebook.step()
        control = self.notebook.controls.get(name)
        if control is not None and control.defined:
            self.notebook.set_values({name: value}, "author")
            self.applied = None

    @precondition(lambda self: self.ordinary is not None)
    @rule(value=_value, run=st.booleans())
    def author_edits_cell(self, value: int, run: bool) -> None:
        self.notebook.step()
        self.notebook.edit_cell(f"s = {value}", "author")
        if run:
            self.notebook.run_cell("author")
        self.applied = None

    @rule(after=st.integers(0, 80), kind=st.sampled_from(["error", "lost", "refused", "cancel"]))
    def host_fails(self, after: int, kind: str) -> None:
        self.notebook.faults[self.notebook.requests + after] = kind

    @precondition(lambda self: self.primary is None)
    @rule()
    def caller_fails(self) -> None:
        try:
            raise RuntimeError("capture failed")
        except RuntimeError as error:
            self.primary = error

    def teardown(self) -> None:
        try:
            if self.driving is not None:
                self.notebook.step()
                self.notebook.restoring = True
                held = self._inputs()
                writes = self.notebook.writes
                primary = self.primary
                try:
                    if primary is None:
                        self.driving.__exit__(None, None, None)
                    else:
                        suppressed = self.driving.__exit__(
                            type(primary), primary, primary.__traceback__
                        )
                        assert not suppressed, "teardown swallowed the caller's failure"
                except HostError as error:
                    assert primary is None, "a restoration failure replaced the caller's failure"
                    raised, reported = True, _reported(error)
                else:
                    raised = primary is not None and bool(cleanup_failures(primary))
                    reported = _reported(primary) if primary is not None else ""
                if self.restore:
                    self._check(raised, reported)
                else:
                    self._check_unrestored(raised, held, writes)
            if hasattr(self, "host"):
                self.portal.call(self.host.aclose)
        finally:
            self.portal_context.__exit__(None, None, None)

    def _inputs(self) -> dict[str, object]:
        values: dict[str, object] = {
            name: (control.python, control.defined)
            for name, control in self.notebook.controls.items()
        }
        if self.notebook.cell is not None:
            values["s"] = self.notebook.cell.code
        return values

    def _check_unrestored(self, raised: bool, held: dict[str, object], writes: int) -> None:
        assert not raised, "an unrestored exit reported a restoration failure"
        assert self.notebook.writes == writes, "an unrestored exit sent a write"
        assert self._inputs() == held, "an unrestored exit changed an input"
        if self.applied is not None:
            # Without a value read, the recorder takes a view whose frontend shows
            # its constructor value to hold that value.
            names = [name for name in self.applied if self.reads or name != "v"]
            controls = {name: self.notebook.controls[name].python for name in names}
            assert controls == {name: self.applied[name] for name in names}, (
                "the controls left the last applied state"
            )

    def _check(self, raised: bool, reported: str) -> None:
        notebook = self.notebook
        faults = notebook.restore_faults
        # After one failed request restoration still returns every input whose
        # outcome that request did not hide. After more, it names what it left.
        single = len(faults) <= 1
        cell = notebook.cell
        unsettled = conflicted = attributable = False
        left: list[str] = []
        authored = cell is not None and cell.writer == "author"
        if cell is not None and authored:
            assert "s" not in notebook.restored, "restoration replaced the cell"
            conflicted |= cell.recorded
        elif cell is not None and (cell.code, cell.value) != (
            f"s = {self.ordinary}",
            self.ordinary,
        ):
            assert not single, "the cell was not restored"
            left.append("s")
        for name, control in notebook.controls.items():
            if name in self.untracked:
                # Restoration never knew the value of this control.
                continue
            restored = control.defined and control.python == self.baseline[name]
            if control.writer == "author" and control.window:
                # Another client recreated this control between a recorder run or
                # write and the recorder's next complete read of the controls.
                attributable = True
            elif control.writer == "author":
                assert name not in notebook.restored, f"restoration replaced {name!r}"
                conflicted |= control.recorded or name in notebook.rebuilt
            elif control.uncertain or name in notebook.unknowable:
                # A failed or unanswered write hid the outcome of a write to it.
                unsettled |= control.uncertain
                if not restored:
                    left.append(name)
            elif not control.defined and name == "d" and authored:
                # Only a run of its defining cell, which restoration leaves to
                # the other client, defines `d` again.
                assert conflicted, "an undefined control hid the cell conflict"
            elif not restored or control.shown not in (self.baseline[name], self.shown[name]):
                # A write of the baseline replaces a stale frontend value, so the
                # frontend shows the baseline or the value it showed before.
                assert not single, f"{name!r} was not restored"
                left.append(name)
        for name in left:
            assert f"'{name}'" in reported, f"restoration left {name!r} without naming it"
        if faults:
            assert raised, "restoration hid a host failure"
            return
        if unsettled or conflicted:
            assert raised, "restoration hid a conflict or an unconfirmed write"
        else:
            assert not raised or attributable, "restoration failed without a conflicting edit"


class _OwnedHost(HostClient):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("adapters", (StudioStyleAdapter(),))
        super().__init__(*args, **kwargs)

    def owns(self, notebook_id: str) -> bool:
        return True


ControlRestorationMachine.TestCase.settings = settings(
    max_examples=400, stateful_step_count=10, deadline=None
)
test_restore_returns_recorded_controls_to_their_baseline = ControlRestorationMachine.TestCase


def _ordinary_notebook(
    baseline: dict[str, int] | None = None, ordinary: int = 0
) -> tuple[_ScopedNotebook, HostClient, StateSpace]:
    values = baseline or {"a": 0, "b": 0, "c": 0, "d": 0}
    notebook = _ScopedNotebook(values, ordinary=ordinary)
    host = _OwnedHost(
        "http://localhost/api/marimo/v1", "host", transport=httpx.MockTransport(notebook.reply)
    )
    states = StateSpace(default_state="base", states={"base": {**values, "s": ordinary}})
    return notebook, host, states


@pytest.mark.asyncio
async def test_restoring_ordinary_inputs_leaves_an_author_control_edit() -> None:
    notebook, host, states = _ordinary_notebook()
    async with host:
        with pytest.raises(HostError) as caught:
            async with drive_states(host, "n", states, ordinary=("s",)) as driver:
                await driver.move({"a": 0, "b": 0, "c": 2, "d": 1, "s": 1})
                notebook.set_values({"c": 3}, "author")
    assert caught.value.code == "conflict"
    assert notebook.controls["c"].python == 3
    assert notebook.cell is not None
    assert (notebook.cell.code, notebook.cell.value) == ("s = 0", 0)


def _first(
    route: str, kind: str, *, after: str | None = None, skip: int = 0
) -> Callable[[str], str | None]:
    """Fail a request to `route`, counting only requests after the first one to `after`."""
    armed = after is None
    remaining = skip

    def trap(current: str) -> str | None:
        nonlocal armed, remaining
        if not armed:
            armed = current == after
            return None
        if current != route or remaining < 0:
            return None
        remaining -= 1
        return kind if remaining < 0 else None

    return trap


@pytest.mark.asyncio
async def test_restoration_leaves_a_cell_whose_edit_the_host_refused() -> None:
    notebook, host, states = _ordinary_notebook()
    notebook.trap = _first("notebooks/n/edits", "refused")
    async with host:
        with pytest.raises(HostError) as caught:
            async with drive_states(host, "n", states, ordinary=("s",)) as driver:
                try:
                    await driver.move({"a": 0, "b": 0, "c": 1, "d": 1, "s": 1})
                finally:
                    notebook.edit_cell("s = 2", "author")
    assert cleanup_failures(caught.value) == ()
    assert notebook.cell is not None and notebook.cell.code == "s = 2"


@pytest.mark.asyncio
async def test_ordinary_state_refuses_a_control_replaced_by_another_client() -> None:
    notebook, host, states = _ordinary_notebook()
    async with host, drive_states(host, "n", states, ordinary=("s",), restore=False) as driver:
        await driver.move({"a": 1, "b": 3, "c": 0, "d": 0, "s": 0})
        notebook.set_values({"a": 0}, "author")
        edits = notebook.writes
        with pytest.raises(HostError, match="replaced between recorded states"):
            await driver.move({"a": 0, "b": 3, "c": 0, "d": 0, "s": 1})
        assert notebook.writes == edits


@pytest.mark.asyncio
async def test_restoration_reapplies_a_control_recreated_before_a_failed_read() -> None:
    # `b` holds 2 against its constructor value `a.value`. The recorder's write
    # to `a` reruns the cell that builds `b`, and the next read fails.
    notebook = _ScopedNotebook({"a": 0, "b": 2, "c": 0})
    notebook.trap = _first("notebooks/n/runtime/studio/widgets", "error", after=_SEND, skip=1)
    host = HostClient(
        "http://localhost/api/marimo/v1",
        "host",
        transport=httpx.MockTransport(notebook.reply),
        adapters=(StudioStyleAdapter(),),
    )
    states = StateSpace(default_state="s", states={"s": {"a": 1, "b": 2}})
    async with host, drive_states(host, "n", states, ordinary=()) as driver:
        with pytest.raises(HostError) as caught:
            await driver.move({"a": 1, "b": 2, "c": 0})
        assert caught.value.status == 503
        notebook.trap = None
    assert [(notebook.controls[n].python, notebook.controls[n].shown) for n in "ab"] == [
        (0, 0),
        (2, 2),
    ]


@pytest.mark.asyncio
async def test_restoration_reapplies_a_rerun_control_whose_stale_frontend_shows_the_baseline() -> (
    None
):
    # `d` holds 2 against its constructor value `s`. The state run rebuilds
    # `d` at 1 while its frontend still shows 2, then the state fails.
    notebook, host, states = _ordinary_notebook({"a": 0, "b": 0, "c": 0, "d": 2})
    async with host:
        with pytest.raises(HostError) as caught:
            async with drive_states(host, "n", states, ordinary=("s",)) as driver:
                with pytest.raises(HostError, match="rejects"):
                    await driver.move({"a": 0, "b": 0, "c": 9, "d": 2, "s": 1})
                notebook.edit_cell("s = 3", "author")
    assert caught.value.code == "conflict"
    assert "'s' (another client changed its defining cell)" in str(caught.value)
    assert (notebook.controls["d"].python, notebook.controls["d"].shown) == (2, 2)


def _mock_host(notebook: _ScopedNotebook) -> HostClient:
    return _OwnedHost(
        "http://localhost/api/marimo/v1", "host", transport=httpx.MockTransport(notebook.reply)
    )


@pytest.mark.asyncio
async def test_baseline_of_a_rerun_control_is_the_value_python_holds() -> None:
    # `b` was set to 2, then a write to `a` recreated it at its constructor value 1.
    notebook = _ScopedNotebook({"a": 1, "b": 1, "c": 0}, frontends={"b": 2})
    states = StateSpace(default_state="base", states={"base": {}, "low": {"a": 0, "b": 0}})
    async with _mock_host(notebook) as host, drive_states(host, "n", states, ordinary=()) as driver:
        assert driver.entries[0] == (("base",), {"a": 1, "b": 1})
        for _, inputs in driver.visits:
            await driver.move(inputs)
    assert notebook.controls["b"].python == 1


@pytest.mark.asyncio
async def test_discover_states_takes_a_rerun_control_default_from_python() -> None:
    notebook = _ScopedNotebook({"a": 1, "b": 1, "c": 0}, frontends={"b": 2})
    async with _mock_host(notebook) as host:
        states = await discover_states(host, "n", names=("b",))
    assert states.states[states.default_state] == {"b": 1}


_SWEEPS: dict[str, tuple[dict[str, int], int | None, dict[str, JsonValue]]] = {
    "controls": ({"a": 0, "b": 2, "c": 0, "u": 1}, None, {"a": 1, "b": 3, "c": 1}),
    "ordinary": ({"a": 0, "b": 0, "c": 0, "d": 2}, 0, {"a": 1, "b": 1, "c": 1, "d": 3, "s": 1}),
}


async def _restore_with_fault(
    scenario: str, index: int | tuple[int, ...] | None = None, kind: str = "error"
) -> tuple[_ScopedNotebook, HostError | None, int]:
    baseline, ordinary, target = _SWEEPS[scenario]
    notebook = _ScopedNotebook(baseline, ordinary)
    row: dict[str, JsonValue] = {name: baseline[name] for name in target if name != "s"}
    if ordinary is not None:
        row["s"] = ordinary
    states = StateSpace(default_state="base", states={"base": row})
    raised = None
    start = None
    async with _mock_host(notebook) as host:
        try:
            async with drive_states(
                host, "n", states, ordinary=() if ordinary is None else ("s",)
            ) as driver:
                await driver.move(target)
                notebook.step()
                notebook.restoring = True
                start = notebook.requests
                for offset in (index,) if isinstance(index, int) else index or ():
                    notebook.faults[start + offset] = kind
        except HostError as error:
            raised = error
    assert start is not None, "the baseline move failed before restoration could be exercised"
    return notebook, raised, notebook.requests - start


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["error", "lost", "refused"])
@pytest.mark.parametrize("scenario", list(_SWEEPS))
async def test_restoration_returns_every_input_after_one_failed_request(
    scenario: str, kind: str
) -> None:
    _, raised, requests = await _restore_with_fault(scenario)
    assert raised is None
    baseline, ordinary, _ = _SWEEPS[scenario]
    for index in range(requests):
        notebook, raised, _ = await _restore_with_fault(scenario, index, kind)
        assert raised is not None, f"request {index} failed silently"
        left = {
            name: (control.python, control.defined)
            for name, control in notebook.controls.items()
            if name not in notebook.unknowable
            and (not control.defined or control.python != baseline[name])
        }
        assert left == {}, f"a failed request {index} left {left}"
        named = set(re.findall(r"'(\w+)' \(", str(raised)))
        assert named <= notebook.unknowable, f"request {index} reported {named} as left"
        if notebook.cell is not None:
            assert notebook.cell.code == f"s = {ordinary}", f"request {index} left the cell"
            assert notebook.cell.value == ordinary, f"request {index} left the cell unrun"


@pytest.mark.asyncio
@pytest.mark.parametrize("restore", [True, False])
async def test_a_write_round_leaves_a_recreated_control_another_client_wrote(
    restore: bool,
) -> None:
    # The write to `a` recreates `b`. Another client writes the new `b` before
    # the write's confirming read.
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0})
    sends = 0

    def author(route: str) -> None:
        nonlocal sends
        sends += route == _SEND
        if sends == 1 and route == "notebooks/n/events" and notebook.controls["b"].update == 0:
            notebook.set_values({"b": 3}, "author")

    notebook.trap = lambda route: author(route)
    states = StateSpace(default_state="s", states={"s": {"a": 0, "b": 0, "c": 0}})
    async with _mock_host(notebook) as host:
        try:
            async with drive_states(host, "n", states, ordinary=(), restore=restore) as driver:
                with pytest.raises(HostError, match="changed after the write recreated it"):
                    await driver.move({"a": 1, "b": 2, "c": 0})
        except HostError:
            assert restore
    assert sends == 1
    assert notebook.controls["b"].python == 3


@pytest.mark.asyncio
async def test_restoration_returns_an_undeclared_control_the_recorder_recreated() -> None:
    # `u` holds 2 against its constructor value `c.value`, and no state declares it.
    notebook = _ScopedNotebook({"a": 0, "c": 0, "u": 2})
    states = StateSpace(default_state="base", states={"base": {}, "high": {"c": 1}})
    async with _mock_host(notebook) as host, drive_states(host, "n", states, ordinary=()) as driver:
        for _, inputs in driver.visits:
            await driver.move(inputs)
        assert notebook.controls["u"].python == 1
    assert (notebook.controls["u"].python, notebook.controls["u"].shown) == (2, 2)


@pytest.mark.asyncio
async def test_restoration_leaves_an_undeclared_control_another_client_changed() -> None:
    notebook = _ScopedNotebook({"a": 0, "c": 0, "u": 2})
    states = StateSpace(default_state="base", states={"base": {}, "high": {"c": 1}})
    async with _mock_host(notebook) as host:
        with pytest.raises(HostError, match="'u'"):
            async with drive_states(host, "n", states, ordinary=()) as driver:
                for _, inputs in driver.visits:
                    await driver.move(inputs)
                notebook.set_values({"u": 3}, "author")
    # Restoring `c` reruns the cell that builds `u`, and restoration writes no value to `u`.
    assert notebook.controls["u"].shown == 3


@pytest.mark.asyncio
async def test_an_unrestored_recording_reads_only_its_declared_controls() -> None:
    # Each state that moves `c` recreates `u`, which no state declares.
    notebook = _ScopedNotebook({"a": 0, "c": 0, "u": 2})
    states = StateSpace(default_state="base", states={"base": {}, "x": {"c": 1}, "y": {"c": 2}})

    async def reading(request: httpx.Request) -> httpx.Response:
        if "/studio/variables/" in request.url.path:
            assert request.url.path.endswith(f"/{notebook.controls['c'].variable_id}/value")
        return await notebook.reply(request)

    async with (
        _OwnedHost(
            "http://localhost/api/marimo/v1", "host", transport=httpx.MockTransport(reading)
        ) as host,
        drive_states(host, "n", states, ordinary=(), restore=False) as driver,
    ):
        for _, inputs in driver.visits:
            assert set(await driver.move(inputs)) == {"c"}
    assert notebook.controls["c"].python == 2


@pytest.mark.asyncio
async def test_restoration_stops_after_two_failed_requests_and_names_what_it_left() -> None:
    notebook, host, states = _ordinary_notebook({"a": 0, "b": 0, "c": 0, "d": 2})
    async with host:
        with pytest.raises(HostError) as caught:
            async with drive_states(host, "n", states, ordinary=("s",)) as driver:
                await driver.move({"a": 0, "b": 0, "c": 0, "d": 3, "s": 1})
                notebook.faults.update({notebook.requests: "error", notebook.requests + 1: "error"})
                start = notebook.requests
    assert notebook.requests - start == 2
    assert notebook.cell is not None and notebook.cell.code != "s = 0"
    assert "'s'" in _reported(caught.value) and "'d'" in _reported(caught.value)


def _reported(error: BaseException) -> str:
    return "\n".join((str(error), *cleanup_failures(error)))


async def _unreachable(extra: int, ordinary: int | None) -> tuple[int, HostError]:
    baseline: dict[str, int] = {"a": 0, "b": 0, "c": 0}
    baseline.update((f"x{index}", 0) for index in range(extra))
    if ordinary is not None:
        baseline["d"] = 0
    notebook = _ScopedNotebook(baseline, ordinary)
    down = False
    requests = 0

    async def reply(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        if down:
            requests += 1
            raise httpx.ConnectError("The host is unreachable.", request=request)
        return await notebook.reply(request)

    row: dict[str, JsonValue] = dict(baseline)
    target: dict[str, JsonValue] = {**baseline, "a": 1, "c": 1}
    if ordinary is not None:
        row["s"], target["s"] = ordinary, 1
    states = StateSpace(default_state="base", states={"base": row})
    host = _OwnedHost(
        "http://localhost/api/marimo/v1", "host", transport=httpx.MockTransport(reply)
    )
    async with host:
        with pytest.raises(HostError) as caught:
            async with drive_states(
                host, "n", states, ordinary=() if ordinary is None else ("s",)
            ) as driver:
                await driver.move(target)
                down = True
    return requests, caught.value


@pytest.mark.asyncio
@pytest.mark.parametrize("ordinary", [None, 0])
async def test_restoration_against_an_unreachable_host_makes_two_requests(
    ordinary: int | None,
) -> None:
    for extra in (0, 40):
        requests, error = await _unreachable(extra, ordinary)
        assert requests == 2, f"{3 + extra} controls made {requests} requests"
        assert "'a'" in _reported(error) and "'c'" in _reported(error)
        if ordinary is not None:
            assert "'s'" in _reported(error)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["lost", "error"])
@pytest.mark.parametrize("route", ["notebooks/n/edits", "notebooks/n/runtime/runs"])
async def test_a_restoration_retry_applies_the_cell_edit_and_run_once(
    route: str, kind: str
) -> None:
    notebook, host, states = _ordinary_notebook()
    async with host:
        with pytest.raises(HostError):
            async with drive_states(host, "n", states, ordinary=("s",)) as driver:
                await driver.move({"a": 0, "b": 0, "c": 0, "d": 1, "s": 1})
                assert notebook.cell is not None
                etag, runs = notebook.cell.etag, len(notebook.runs)
                notebook.trap = _first(route, kind)
    assert notebook.cell is not None and (notebook.cell.code, notebook.cell.value) == ("s = 0", 0)
    assert (notebook.cell.etag - etag, len(notebook.runs) - runs) == (1, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", list(_SWEEPS))
async def test_restoration_names_every_input_it_leaves_after_two_failed_requests(
    scenario: str,
) -> None:
    _, _, requests = await _restore_with_fault(scenario)
    baseline, ordinary, _ = _SWEEPS[scenario]
    for first in range(requests):
        # The next request makes two consecutive failures. Later ones separate them.
        for second in sorted({first + 1, *range(first + 2, requests, 5)} - {requests}):
            notebook, raised, _ = await _restore_with_fault(scenario, (first, second))
            left = [
                name
                for name, control in notebook.controls.items()
                if (control.python, control.shown) != (baseline[name], baseline[name])
            ]
            if notebook.cell is not None and notebook.cell.code != f"s = {ordinary}":
                left.append("s")
            assert raised is not None, f"faults at {first} and {second} failed silently"
            unnamed = [name for name in left if f"'{name}'" not in _reported(raised)]
            assert unnamed == [], f"faults at {first} and {second} left {unnamed} unnamed"


@pytest.mark.asyncio
@pytest.mark.parametrize("shown", [None, 3])
async def test_baseline_of_a_view_control_is_the_value_python_holds(shown: int | None) -> None:
    # `v` views an element constructed at 1 whose parent now holds 3.
    notebook = _ScopedNotebook(
        {"a": 0, "b": 0, "c": 0, "v": 3}, view=1, frontends=None if shown is None else {"v": 3}
    )
    states = StateSpace(default_state="base", states={"base": {}, "x": {"c": 2, "v": 3}})
    async with _mock_host(notebook) as host, drive_states(host, "n", states, ordinary=()) as driver:
        assert driver.entries[0] == (("base",), {"c": 0, "v": 3})


@pytest.mark.asyncio
async def test_a_state_leaves_a_view_control_that_holds_its_value_unwritten() -> None:
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0, "v": 3}, view=1, frontends={"v": 3})
    states = StateSpace(default_state="base", states={"base": {}, "x": {"c": 2, "v": 3}})
    async with _mock_host(notebook) as host, drive_states(host, "n", states, ordinary=()) as driver:
        for _, inputs in driver.visits:
            await driver.move(inputs)
        assert notebook.controls["c"].python == 2
    assert (notebook.controls["v"].python, notebook.controls["c"].python) == (3, 0)
    assert notebook.controls["v"].writer is None


@pytest.mark.asyncio
async def test_discover_states_reads_the_value_of_a_view_control() -> None:
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0, "v": 3}, view=1)
    async with _mock_host(notebook) as host:
        states = await discover_states(host, "n", names=("v",))
    assert states.states[states.default_state] == {"v": 3}


@pytest.mark.asyncio
async def test_a_host_that_grants_no_value_read_records_never_set_controls() -> None:
    # A Studio view grants reads only for the selectors it declares.
    notebook = _ScopedNotebook({"a": 1, "b": 1, "c": 2})
    notebook.grants_reads = False
    states = StateSpace(default_state="base", states={"base": {}, "high": {"a": 3, "c": 3}})
    async with _mock_host(notebook) as host, drive_states(host, "n", states, ordinary=()) as driver:
        assert driver.entries[0] == (("base",), {"a": 1, "c": 2})
        for _, inputs in driver.visits:
            await driver.move(inputs)
        assert (notebook.controls["a"].python, notebook.controls["c"].python) == (3, 3)
    assert [notebook.controls[name].python for name in "abc"] == [1, 1, 2]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("baseline", "frontends", "view", "grants"),
    [
        ({"a": 0, "b": 0, "c": 0, "v": 3}, {"v": 2}, 1, False),
        ({"a": 0, "b": 0, "c": 0, "r": "a"}, {"r": "b"}, None, True),
    ],
)
async def test_a_declared_control_whose_value_cannot_be_determined_names_the_fix(
    baseline: dict[str, Any],
    frontends: dict[str, Any],
    view: int | None,
    grants: bool,
) -> None:
    # The frontend value differs from the constructor value, and no read says
    # which one Python holds.
    notebook = _ScopedNotebook(baseline, frontends=frontends, view=view)
    notebook.grants_reads = grants
    (name,) = frontends
    states = StateSpace(default_state="base", states={"base": {name: baseline[name]}})
    async with _mock_host(notebook) as host:
        with pytest.raises(HostError) as caught:
            async with drive_states(host, "n", states, ordinary=()):
                pytest.fail("The recorder accepted a baseline it could not read.")
    assert f"value of control '{name}' cannot be determined" in str(caught.value)
    assert "Set the control once" in str(caught.value)


@pytest.mark.asyncio
async def test_a_value_another_client_sets_during_a_move_fails_the_move() -> None:
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0})
    sends = 0

    reads = 0

    def author(route: str) -> None:
        nonlocal sends, reads
        sends += route == _SEND
        reads += sends == 1 and route == "notebooks/n/events"
        # The write's discovery and confirmation precede the driver's next read.
        if reads == 3:
            notebook.set_values({"c": 3}, "author")

    notebook.trap = lambda route: author(route)
    states = StateSpace(default_state="s", states={"s": {"a": 0, "c": 0}})
    async with (
        _mock_host(notebook) as host,
        drive_states(host, "n", states, ordinary=(), restore=False) as driver,
    ):
        with pytest.raises(HostError, match="changed by another client"):
            await driver.move({"a": 1, "c": 1})
    assert notebook.controls["c"].python == 3


def _cancel_after_each_send(
    notebook: _ScopedNotebook, author: Mapping[str, int] | None = None
) -> list[str]:
    """Cancel the caller during the request after each widget write, as a signal can.

    `author` gives values another client sets at that moment. Returns the
    routes whose requests delivered a cancellation.
    """
    cancelled: list[str] = []
    armed = False

    def trap(route: str) -> str | None:
        nonlocal armed
        if route == _SEND:
            armed = True
            return None
        if not armed:
            return None
        armed = False
        if author is not None:
            notebook.set_values(author, "author")
        cancelled.append(route)
        return "cancel"

    notebook.trap = trap
    return cancelled


@pytest.mark.asyncio
async def test_a_move_cancelled_during_its_confirmation_restores_the_control() -> None:
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0})
    cancelled = _cancel_after_each_send(notebook)
    states = StateSpace(default_state="s", states={"s": {"c": 0}})
    cleanup: tuple[str, ...] = ()
    async with _mock_host(notebook) as host:
        with anyio.CancelScope() as scope:
            notebook.cancel = scope.cancel
            try:
                async with drive_states(host, "n", states, ordinary=()) as driver:
                    await driver.move({"c": 2})
                    # The mock transport never yields, so the cancellation lands here.
                    await anyio.lowlevel.checkpoint()
            except anyio.get_cancelled_exc_class() as error:
                cleanup = cleanup_failures(error)
                raise
    assert scope.cancelled_caught
    # The second cancellation arrives during restoration's own write.
    assert len(cancelled) == 2
    assert cleanup == ()
    control = notebook.controls["c"]
    assert (control.python, control.shown) == (0, 0)


@pytest.mark.asyncio
async def test_a_move_cancelled_during_its_confirmation_leaves_an_author_value() -> None:
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0})
    _cancel_after_each_send(notebook, author={"c": 3})
    states = StateSpace(default_state="s", states={"s": {"c": 0}})
    async with _mock_host(notebook) as host:
        with anyio.CancelScope() as scope:
            notebook.cancel = scope.cancel
            with pytest.raises(HostError, match="did not settle") as caught:
                async with drive_states(host, "n", states, ordinary=()) as driver:
                    await driver.move({"c": 2})
    assert not scope.cancelled_caught
    assert notebook.controls["c"].python == 3
    (cleanup,) = cleanup_failures(caught.value)
    assert "'c' (its last write is unconfirmed)" in cleanup


@pytest.mark.asyncio
async def test_restoration_reports_controls_that_never_settle() -> None:
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0})
    states = StateSpace(default_state="s", states={"s": {"a": 0, "c": 0}})
    async with _mock_host(notebook) as host:
        with pytest.raises(HostError) as caught:
            async with drive_states(host, "n", states, ordinary=()) as driver:
                await driver.move({"a": 1, "c": 1})
                notebook.trap = lambda route: "refused" if route == _SEND else None
    assert cleanup_failures(caught.value)
    assert (notebook.controls["a"].python, notebook.controls["c"].python) == (1, 1)


async def _expect(host: HostClient, names: tuple[str, ...]) -> tuple[InputDriver, InputSnapshot]:
    inputs = require_driver((await resolve_drivers(host, "n")).inputs, "drive controls")
    expected = await inputs.read_state("n", names=names)
    assert set(expected.controls) == set(names)
    return inputs, expected


@pytest.mark.asyncio
async def test_compare_and_set_reports_a_value_the_runtime_rejects() -> None:
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0})
    notebook.rejects.add(("c", 2))
    async with _mock_host(notebook) as host:
        inputs, expected = await _expect(host, ("c",))
        with pytest.raises(HostError) as caught:
            await inputs.set_values("n", {"c": 2}, expected=expected)
    assert caught.value.code == "value-rejected"


@pytest.mark.asyncio
async def test_compare_and_set_reports_a_rewrite_the_runtime_ignores() -> None:
    # The write to `a` recreates `b`, and the runtime ignores the rewrite of `b`.
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0})
    notebook.rejects.add(("b", 2))
    async with _mock_host(notebook) as host:
        inputs, expected = await _expect(host, ("a", "b"))
        with pytest.raises(HostError, match="did not confirm its write"):
            await inputs.set_values("n", {"a": 1, "b": 2}, expected=expected)


@pytest.mark.asyncio
async def test_a_state_that_leaves_a_declared_control_undefined_fails_and_restores_it() -> None:
    notebook, host, states = _ordinary_notebook()
    notebook.optional = True
    async with host:
        with pytest.raises(HostError, match="declared control is missing"):
            async with drive_states(host, "n", states, ordinary=("s",)) as driver:
                await driver.move({"a": 0, "b": 0, "c": 0, "d": 0, "s": 3})
    assert notebook.cell is not None and notebook.cell.code == "s = 0"
    d = notebook.controls["d"]
    assert (d.defined, d.python) == (True, 0)


@pytest.mark.asyncio
async def test_a_failed_cancellation_of_a_state_run_is_reported() -> None:
    notebook, host, states = _ordinary_notebook()
    follow = _first("notebooks/n/events", "error", after="notebooks/n/runtime/runs")
    notebook.trap = lambda route: (
        "error" if route.startswith("notebooks/n/runtime/runs/") else follow(route)
    )
    async with host, drive_states(host, "n", states, ordinary=("s",), restore=False) as driver:
        with pytest.raises(HostError) as caught:
            await driver.move({"a": 0, "b": 0, "c": 0, "d": 1, "s": 1})
    assert caught.value.status == 503
    assert cleanup_failures(caught.value) == ("state run cancellation also failed: HostError",)


@pytest.mark.asyncio
async def test_a_write_round_checks_that_a_recreated_control_accepts_its_value() -> None:
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0})
    # The write to `a` recreates `b` as a slider that stops at 1.
    notebook.trap = lambda route: notebook.stops.update(b=1) if route == _SEND else None
    async with _mock_host(notebook) as host:
        inputs, expected = await _expect(host, ("a", "b"))
        with pytest.raises(HostError, match="'b' rejects this frontend value"):
            await inputs.set_values("n", {"a": 1, "b": 2}, expected=expected)


@pytest.mark.asyncio
async def test_a_write_whose_control_is_recreated_in_every_round_fails() -> None:
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0})
    previous = None

    def author(route: str) -> None:
        nonlocal previous
        # Another client's write to `a` recreates `b` after each write lands.
        if previous == _SEND:
            notebook.set_values({"a": 1}, "author")
        previous = route

    notebook.trap = lambda route: author(route)
    async with _mock_host(notebook) as host:
        inputs, expected = await _expect(host, ("b",))
        with pytest.raises(HostError, match="'b' was replaced during the widget update"):
            await inputs.set_values("n", {"b": 2}, expected=expected)


@pytest.mark.asyncio
async def test_baseline_of_a_label_mapped_dropdown_is_its_selected_key() -> None:
    # `m` maps label "a" to "b". The author selected "b", then a write to `a`
    # recreated `m` at its constructor label "a" while its frontend shows ["b"].
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0, "m": ["a"]}, frontends={"m": ["b"]})
    states = StateSpace(default_state="base", states={"base": {}, "x": {"c": 1, "m": ["a"]}})
    async with _mock_host(notebook) as host, drive_states(host, "n", states, ordinary=()) as driver:
        assert driver.entries[0] == (("base",), {"c": 0, "m": ["a"]})
        for _, inputs in driver.visits:
            await driver.move(inputs)
    assert notebook.controls["m"].python == ["a"]


@pytest.mark.asyncio
async def test_an_undeclared_control_whose_value_cannot_be_determined_is_left_untracked() -> None:
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0, "r": "a"}, frontends={"r": "b"})
    states = StateSpace(default_state="base", states={"base": {}, "x": {"a": 1}})
    async with _mock_host(notebook) as host, drive_states(host, "n", states, ordinary=()) as driver:
        for _, inputs in driver.visits:
            await driver.move(inputs)
    # Restoring `a` recreated `r` at its constructor label, and restoration
    # writes nothing to a control whose value it never knew.
    assert (notebook.controls["a"].python, notebook.controls["r"].python) == (0, "a")


@pytest.mark.asyncio
async def test_a_value_read_outside_the_control_domain_falls_back_to_the_frontend() -> None:
    # `v` reads 3 from its parent, which its slider, stopping at 2, cannot show.
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0, "v": 3}, view=1)
    notebook.stops["v"] = 2
    states = StateSpace(default_state="base", states={"base": {}, "x": {"v": 1}})
    async with _mock_host(notebook) as host, drive_states(host, "n", states, ordinary=()) as driver:
        assert driver.entries[0] == (("base", "x"), {"v": 1})


@pytest.mark.asyncio
async def test_a_server_failure_on_a_value_read_fails_the_baseline() -> None:
    # `v` views an element whose parent another client set to 3. Its frontend
    # shows the constructor value 1, so only the read tells the two apart.
    notebook = _ScopedNotebook({"a": 0, "b": 0, "c": 0, "v": 3}, view=1)
    notebook.failing_reads = 1
    states = StateSpace(default_state="base", states={"base": {}, "x": {"v": 3}})
    async with _mock_host(notebook) as host:
        with pytest.raises(HostError) as caught:
            async with drive_states(host, "n", states, ordinary=()):
                pytest.fail("The recorder guessed a baseline after a failed value read.")
    assert caught.value.status == 503


def _key(values: Mapping[str, object]) -> str:
    return json.dumps(values, sort_keys=True)


@st.composite
def _state_plans(draw: st.DrawFn) -> tuple[StateSpace, dict[str, int]]:
    rows = draw(
        st.dictionaries(
            st.sampled_from(["month", "quarter", "week", "year"]),
            st.fixed_dictionaries({}, optional={"a": _value, "c": _value}),
            max_size=4,
        )
    )
    matrix: dict[str, list[JsonValue]] = draw(
        st.dictionaries(
            st.sampled_from(["a", "c"]),
            st.lists(_value, min_size=1, max_size=3, unique=True),
            max_size=2,
        )
    )
    combinations = 1
    for domain in matrix.values():
        combinations *= len(domain)
    names = [*rows, *(f"matrix-{index:06d}" for index in range(combinations if matrix else 0))]
    if not names:
        rows = {"week": {}}
        names = ["week"]
    default = draw(st.sampled_from(names))
    a = draw(_value)
    baseline = {"a": a, "b": a, "c": draw(_value)}
    return StateSpace(default_state=default, states=rows, matrix=matrix), baseline


async def _visit(
    space: StateSpace, baseline: dict[str, int], *, restore: bool
) -> tuple[list[tuple[tuple[str, ...], dict[str, object]]], list[int], int]:
    notebook = _ScopedNotebook(baseline)
    transport = httpx.MockTransport(notebook.reply)
    visited: list[tuple[tuple[str, ...], dict[str, object]]] = []
    writes: list[int] = []
    async with (
        HostClient(
            "http://localhost/api/marimo/v1",
            "host",
            transport=transport,
            adapters=(StudioStyleAdapter(),),
        ) as host,
        drive_states(host, "n", space, ordinary=(), restore=restore) as driver,
    ):
        for aliases, inputs in driver.visits:
            await driver.move(inputs)
            visited.append((aliases, dict(inputs)))
            writes.append(notebook.writes)
        before_exit = notebook.writes
    return visited, writes, notebook.writes - before_exit


@settings(max_examples=60, deadline=None)
@given(_state_plans(), st.booleans())
def test_states_visit_each_vector_once_and_start_at_the_baseline(
    plan: tuple[StateSpace, dict[str, int]], restore: bool
) -> None:
    space, baseline = plan
    inputs = sorted({name for row in space.states.values() for name in row})
    start = {name: baseline[name] for name in inputs}
    vectors = {name: {**start, **row} for name, row in space.states.items()}

    visited, writes, exit_writes = anyio.run(lambda: _visit(space, baseline, restore=restore))

    assert sorted(_key(vector) for _, vector in visited) == sorted(
        {_key(vector) for vector in vectors.values()}
    )
    for aliases, vector in visited:
        assert set(aliases) == {name for name, row in vectors.items() if row == vector}
    if start in vectors.values():
        assert visited[0][1] == start
    path = [start, *(vector for _, vector in visited)]
    moves = [int(before != after) for before, after in itertools.pairwise(path)]
    assert writes == [sum(moves[: index + 1]) for index in range(len(moves))]
    assert exit_writes == int(restore and path[-1] != start)
