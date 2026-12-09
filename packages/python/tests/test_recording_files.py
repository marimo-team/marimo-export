from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from external_adapters import StudioStyleAdapter
from hypothesis import given, settings
from hypothesis import strategies as st
from marimo_export.host import HostClient, HostError, MarimoLauncher, open_host
from marimo_export.host.experimental import MarimoResourceReader
from marimo_export.recorder import record
from marimo_export.recording import Event
from marimo_export.recording._model import EventRecord, Media, RecordedState


def _data(event: Event) -> Any:
    """Return one recorded event's frozen row for nested assertions."""
    return event.data


@pytest.mark.asyncio
async def test_view_resource_uses_scoped_site_transport() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/view/public/asset.svg"
        assert "Authorization" not in request.headers
        return httpx.Response(
            200, content=b"<svg/>", headers={"Content-Type": "image/SVG+xml; charset=utf-8"}
        )

    async with HostClient(
        "http://localhost/view/api/marimo/v1", "host-secret", transport=httpx.MockTransport(serve)
    ) as host:
        assert await MarimoResourceReader(host).read_file("notebook", "public/asset.svg") == (
            "image/SVG+xml; charset=utf-8",
            b"<svg/>",
        )
        for path in (
            "public/../hidden",
            "@file/4-a/b",
            "public/%2e%2e/hidden",
            "https://outside.test/asset.svg",
        ):
            with pytest.raises(ValueError):
                await MarimoResourceReader(host).read_file("notebook", path)


@pytest.mark.asyncio
async def test_virtual_file_length_mismatch_is_distinct_from_byte_limit() -> None:
    def serve(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"five!")

    async with HostClient(
        "http://localhost/api/marimo/v1", "host-secret", transport=httpx.MockTransport(serve)
    ) as host:
        with pytest.raises(HostError) as mismatch:
            await MarimoResourceReader(host).read_file(None, "@file/4-file.txt", max_bytes=10)
        with pytest.raises(HostError) as too_large:
            await MarimoResourceReader(host).read_file(None, "@file/4-file.txt", max_bytes=3)

    assert mismatch.value.code == "invalid-response"
    assert too_large.value.code == "too-large"


_member = st.lists(
    st.sampled_from(
        ["a", "é", ".", "-", "%", "%25", "%ff", "%0a", ":", "#", "?", "\\", "\x7f", "\t", "/"]
    ),
    min_size=1,
    max_size=8,
).map("".join)


@st.composite
def _references(draw: st.DrawFn) -> str:
    root = draw(st.sampled_from(["public", "@file", "./public", "/@file"]))
    if root.endswith("@file"):
        member = draw(st.sampled_from(["", "4-", "x-"])) + draw(_member)
    else:
        member = draw(_member)
    return f"{root}/{member}"


@settings(max_examples=300, deadline=None)
@given(_references())
def test_referenced_local_files_are_readable_recordable_or_typed_errors(url: str) -> None:
    html = f'<img src="{url}">'.encode()
    length = 1

    def serve(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * length)

    async def references() -> list[str]:
        nonlocal length
        async with HostClient(
            "http://localhost/api/marimo/v1", "host", transport=httpx.MockTransport(serve)
        ) as host:
            reader = MarimoResourceReader(host)
            paths = list(reader.references(html, "text/html"))
            for path in paths:
                length = int(path.split("/")[1].partition("-")[0]) if path[0] == "@" else 1
                assert await reader.read_file("notebook", path) == (
                    "application/octet-stream",
                    b"x" * length,
                )
            return paths

    try:
        paths = anyio.run(references)
    except HostError as error:
        assert error.code == "invalid-file"
        return
    ready = EventRecord(kind="ready", data={}, id=None)
    for path in paths:
        size = int(path.split("/")[1].partition("-")[0]) if path[0] == "@" else 1
        RecordedState(
            notebook=(ready,),
            controls={},
            widgets=None,
            reads={},
            files={path: Media(sha256="0" * 64, size=size, mimetype="image/png")},
            extensions={},
        )


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_closes_public_css_and_virtual_image_files(tmp_path: Path) -> None:
    from marimo_export.recording import open_recording

    folder = tmp_path / "notebook"
    css = folder / "public" / "css"
    css.mkdir(parents=True)
    stylesheet = b'.plot { background: url("../mark.svg") }'
    (css / "plot.css").write_bytes(stylesheet)
    (css.parent / "mark.svg").write_bytes(b"<svg/>")
    notebook = folder / "report.py"
    notebook.write_text(
        """import marimo

app = marimo.App()


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    mo.Html('<link href="./public/css/plot.css" rel="stylesheet">')
    return


@app.cell
def _(mo):
    mo.image(b"image bytes")
    return


if __name__ == "__main__":
    app.run()
""",
        encoding="utf-8",
    )
    destination = tmp_path / "recording"
    async with open_host(notebook, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (book,),
    ):
        await host.start(book)
        await host.run_cells(book)
        await record(host, book, destination)

    recording = open_recording(destination)
    state = recording.state()
    stylesheet_file = state.file("public/css/plot.css")
    assert stylesheet_file.mimetype == "text/css"
    assert stylesheet_file.bytes == stylesheet
    assert state.file("public/mark.svg").bytes == b"<svg/>"
    (image,) = (path for path in state.file_paths if path.startswith("@file/"))
    assert state.file(image).bytes == b"image bytes"


@pytest.mark.application
@pytest.mark.asyncio
async def test_recording_rejects_a_cell_that_reruns_during_application_capture(
    tmp_path: Path,
) -> None:
    from marimo_export.host import HostError

    notebook = tmp_path / "report.py"
    notebook.write_text(
        "import marimo\n"
        "app = marimo.App()\n\n"
        "@app.cell\ndef _():\n    total = 42\n    total\n    return (total,)\n",
        encoding="utf-8",
    )
    destination = tmp_path / "recording"
    async with open_host(notebook, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (book,),
    ):
        await host.start(book)
        await host.run_cells(book)

        async def rerun(context):
            await host.run_cells(book)
            return {}

        with pytest.raises(HostError, match="changed during recording"):
            await record(host, book, destination, widgets=False, extend_state=rerun)
    assert not destination.exists()


@pytest.mark.application
@pytest.mark.asyncio
async def test_output_selection_keeps_cells_and_reads_with_their_selected_display_items(
    tmp_path: Path,
) -> None:
    from marimo_export import ReadSpec
    from marimo_export.host import HostError
    from marimo_export.recording import RecordingLimits

    notebook = tmp_path / "report.py"
    notebook.write_text(
        """import marimo
app = marimo.App()

@app.cell
def _():
    import marimo as mo
    return (mo,)

@app.cell
def shown():
    selected = 17
    print("chosen console")
    selected
    return (selected,)

@app.cell
def other(mo):
    extra = 23
    print("other console")
    mo.Html('<img src="./public/missing.png">' + "x" * 80000)
    return (extra,)
""",
        encoding="utf-8",
    )
    async with open_host(notebook, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (book,),
    ):
        await host.start(book)
        await host.run_cells(book)
        cells = {
            event.data["cell"]["name"]: event.data["cell"]["id"]
            for event in await host.snapshot(book, kinds=("cell",))
            if event.kind == "cell"
        }
        recorded = await record(
            host,
            book,
            tmp_path / "chosen",
            outputs=(cells["shown"],),
            limits=RecordingLimits(member_bytes=16 * 1024),
            widgets=False,
            reads={"elsewhere": ReadSpec("extra", accept=("application/json",))},
        )
        state = recorded.state()
        assert state.read("elsewhere").bytes == b"23"
        assert state.file_paths == ()
        events = state.snapshot().events
        executions = {
            _data(e)["execution"]["id"]: _data(e)["execution"]["cell_id"]
            for e in events
            if e.kind == "execution"
        }
        assert cells["other"] in executions.values()
        for kind in ("console", "output"):
            assert {
                executions[_data(e)[kind]["execution_id"]] for e in events if e.kind == kind
            } == {cells["shown"]}

        reads_only = await record(host, book, tmp_path / "structure", outputs=(), widgets=False)
        events = reads_only.state().snapshot().events
        assert {e.kind for e in events}.isdisjoint({"console", "output"})
        variable = next(
            _data(e)["variable"]
            for e in events
            if e.kind == "variable" and _data(e)["variable"]["name"] == "extra"
        )
        execution = next(
            _data(e)["execution"]
            for e in events
            if e.kind == "execution" and _data(e)["execution"]["id"] == variable["execution_id"]
        )
        runs = {_data(e)["run"]["id"]: _data(e)["run"] for e in events if e.kind == "run"}
        assert runs[execution["run_id"]]["origin"]["kind"] == "cells"
        assert all(run["origin"]["kind"] != "code" for run in runs.values())
        with pytest.raises(HostError, match="Unknown output cell"):
            await record(
                host, book, tmp_path / "unknown", outputs=("unavailable-cell",), widgets=False
            )


def _snapshot_surface(*, stale: bool = False) -> HostClient:
    import json

    records = []
    for cell, execution, value, plugin in [
        ("choice", "e1", "visible", "marimo-slider"),
        ("password", "e2", "private", "marimo-text"),
    ]:
        fingerprint = "changed" if stale and cell == "password" else cell
        records.extend(
            [
                ("cell", {"id": cell, "code": "...", "code_fingerprint": fingerprint}),
                (
                    "execution",
                    {
                        "id": execution,
                        "cell_id": cell,
                        "run_id": "r",
                        "code_fingerprint": cell,
                        "state": {"status": "completed", "depends_on": {}},
                    },
                ),
                (
                    "variable",
                    {
                        "id": f"v-{cell}",
                        "name": cell,
                        "execution_id": execution,
                        "revision": {"execution_id": execution, "update": 0},
                    },
                ),
                (
                    "output",
                    {
                        "id": f"o-{cell}",
                        "execution_id": execution,
                        "media": {
                            "mimetype": "text/html",
                            "data": (
                                f'<marimo-ui-element object-id="{value}">'
                                f'<{plugin} data-kind="{cell}"></{plugin}></marimo-ui-element>'
                            ),
                        },
                    },
                ),
            ]
        )
    book = {
        "id": "n",
        "name": "report",
        "path": "report.py",
        "project_id": "p",
        "operations": ["studio.widget.read"],
    }
    runtime = {
        "id": "kernel",
        "notebook_id": "n",
        "marimo_version": "0.26.0",
        "state": {"status": "ready"},
    }
    catalog = [
        ("host", {"operations": ["studio.widget.read"]}),
        ("project", {"id": "p", "root": None}),
        ("notebook", book),
        ("runtime", runtime),
    ]
    notebook = [
        ("notebook", book),
        ("runtime", runtime),
        ("document", {"etag": "d", "notebook_id": "n"}),
        (
            "run",
            {
                "id": "r",
                "origin": {"kind": "cells", "cell_ids": ["choice", "password"]},
                "state": {"status": "completed"},
            },
        ),
        *records,
    ]

    def serve(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/studio/widgets"):
            return httpx.Response(
                200,
                json={
                    "runtime_id": "kernel",
                    "values": {"visible": 3, "private": "password-canary"},
                    "models": [],
                },
            )
        kinds = set(request.url.params.get("kinds", "").split(","))
        rows = notebook if "/notebooks/n/" in request.url.path else catalog
        frames = [
            f"event: {kind}\ndata: {json.dumps({kind: row})}\n\n"
            for kind, row in rows
            if kind in kinds
        ]
        frames.append("event: ready\ndata: {}\n\n")
        return httpx.Response(
            200, text="".join(frames), headers={"Content-Type": "text/event-stream"}
        )

    return HostClient(
        "http://localhost/api/marimo/v1",
        "grant",
        transport=httpx.MockTransport(serve),
        adapters=(StudioStyleAdapter(),),
    )


@pytest.mark.asyncio
async def test_widget_replay_records_values_bound_to_retained_controls(tmp_path: Path) -> None:
    from marimo_export.host import HostError

    async with _snapshot_surface() as host:
        recording = await record(host, "n", tmp_path / "public", outputs=("choice",), widgets=True)
        widget = recording.state().snapshot().widgets
        assert widget is not None and widget.values == {"visible": 3}
        with pytest.raises(HostError, match="password control"):
            await record(host, "n", tmp_path / "password", outputs=("password",), widgets=True)


@pytest.mark.asyncio
async def test_only_selected_results_and_their_dependencies_need_to_be_current(
    tmp_path: Path,
) -> None:
    from marimo_export.host import HostError

    async with _snapshot_surface(stale=True) as host:
        recording = await record(host, "n", tmp_path / "valid", outputs=("choice",), widgets=False)
        assert {
            _data(e)["cell"]["id"] for e in recording.state().snapshot().events if e.kind == "cell"
        } == {"choice", "password"}
        with pytest.raises(HostError, match="outdated results"):
            await record(host, "n", tmp_path / "stale", outputs=("password",), widgets=False)
