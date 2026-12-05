from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from external_adapters import StudioStyleAdapter
from marimo_export import ReadSpec, StateSpace, record_notebook
from marimo_export.host import HostClient, HostError, ValueMedia, open_host
from marimo_export.host.marimo import MarimoLauncher
from marimo_export.recorder import ExtensionContext, RecordingPublicationWarning, record
from marimo_export.recording import (
    Event,
    Extension,
    RecordingError,
    RecordingLimits,
    open_recording,
)


def _data(event: Event) -> Any:
    """Return one recorded event's frozen row for nested assertions."""
    return event.data


def snapshot_host(*, failures: str | None = None) -> HostClient:
    operations = ["studio.variable.read"] if failures is not None else []
    book = {"id": "book", "project_id": "p", "path": "analysis.py", "operations": operations}
    catalog = [
        ("host", {"operations": operations}),
        ("project", {"id": "p", "root": None}),
        ("notebook", book),
    ]
    document = {"etag": "d1", "order": ["a"], "notebook_id": "book"}
    notebook: list[tuple[str, Mapping[str, object]]] = [
        ("notebook", book),
        ("document", document),
        (
            "run",
            {
                "id": "earlier",
                "origin": {"kind": "cells", "cell_ids": ["a"]},
                "state": {"status": "completed", "outcome": {"kind": "succeeded"}},
            },
        ),
        ("cell", {"id": "a", "code": "42", "code_fingerprint": "f"}),
        (
            "execution",
            {
                "id": "e1",
                "cell_id": "a",
                "run_id": None,
                "code_fingerprint": "f",
                "created_at": None,
                "runtime_id": None,
                "state": {
                    "status": "completed",
                    "depends_on": {},
                    "outcome": {"kind": "succeeded"},
                },
            },
        ),
        (
            "output",
            {"execution_id": "e1", "id": "o", "media": {"mimetype": "text/plain", "data": "42"}},
        ),
    ]

    revision = {"execution_id": "e1", "update": 0}
    if failures is not None:
        notebook.append(
            ("variable", {"id": "v1", "name": "total", "execution_id": "e1", "revision": revision})
        )

    async def app(scope, receive, send):
        assert scope["method"] == "GET"
        query = httpx.QueryParams(scope["query_string"])
        if scope["path"].endswith("/studio/variables/v1/value"):
            if query.get("pointer") == "/missing":
                response = (
                    httpx.Response(
                        404,
                        headers={"content-type": "application/problem+json"},
                        json={
                            "type": "urn:marimo:problem:not-found",
                            "title": "Not found",
                            "status": 404,
                            "detail": "The pointer selects no value.",
                        },
                    )
                    if failures == "problem"
                    else httpx.Response(404, text="Upstream returned an invalid response.")
                )
            elif query.get("pointer") == "/large":
                response = httpx.Response(
                    413,
                    headers={"content-type": "application/problem+json"},
                    json={
                        "type": "urn:marimo:problem:too-large",
                        "title": "Content too large",
                        "status": 413,
                        "detail": "The representation exceeds the read limit.",
                    },
                )
            elif query.get("accept") == "image/png":
                response = httpx.Response(
                    406,
                    headers={"content-type": "application/problem+json"},
                    json={
                        "type": "urn:example:problem:no-media",
                        "title": "Not acceptable",
                        "status": 406,
                        "detail": "builtins:int has no representation as image/png.",
                        "path": "",
                        "fix": 'accept "application/json"',
                    },
                )
            elif query.get("pointer") == "/failing":
                response = httpx.Response(
                    500,
                    headers={"content-type": "application/problem+json"},
                    json={
                        "type": "urn:marimo:problem:read-failed",
                        "title": "Read failed",
                        "status": 500,
                        "detail": "The host could not execute the value read.",
                    },
                )
            elif query.get("pointer") == "/changing":
                response = httpx.Response(
                    409,
                    headers={"content-type": "application/problem+json"},
                    json={
                        "type": "urn:marimo:problem:nondeterministic",
                        "title": "Nondeterministic",
                        "status": 409,
                        "detail": "The transform gave different bytes on two runs.",
                    },
                )
            else:
                response = httpx.Response(
                    200,
                    json={
                        "variable_id": "v1",
                        "revision": revision,
                        "value": {
                            "kind": "media",
                            "media": {"mimetype": "application/json", "data": "42"},
                        },
                    },
                )
            await send(
                {
                    "type": "http.response.start",
                    "status": response.status_code,
                    "headers": response.headers.raw,
                }
            )
            await send({"type": "http.response.body", "body": response.content})
            return
        rows = notebook if "notebooks/book/" in scope["path"] else catalog
        kinds = query.get("kinds", "").split(",")
        frames = [
            f"event: {kind}\ndata: {json.dumps({kind: body})}\n\n"
            for kind, body in rows
            if kinds == [""] or kind in kinds
        ]
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"text/event-stream")],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": ("".join(frames) + "event: ready\ndata: {}\n\n").encode(),
            }
        )

    return HostClient(
        "http://localhost/api/marimo/v1",
        "grant",
        transport=httpx.ASGITransport(app=app),
        adapters=(StudioStyleAdapter(),),
    )


@pytest.mark.asyncio
async def test_record_a_book_page_from_an_injected_snapshot_host(tmp_path: Path) -> None:
    async with snapshot_host() as host:
        frozen = await record(host, "book", tmp_path / "book")
    state = frozen.state()
    assert state.read_names == ()
    events = state.snapshot().events
    assert [_data(e)["run"]["id"] for e in events if e.kind == "run"] == ["earlier"]
    assert next(_data(e)["output"]["media"]["data"] for e in events if e.kind == "output") == "42"
    assert next(_data(e)["cell"]["code"] for e in events if e.kind == "cell") is None
    frozen.verify()


@pytest.mark.asyncio
async def test_record_publishes_good_reads_alongside_read_problems(tmp_path: Path) -> None:
    reads = {
        "good": ReadSpec("total", accept=("application/json",)),
        "pointer": ReadSpec("total", "/missing", accept=("application/json",)),
        "format": ReadSpec("total", accept=("image/png",)),
        "large": ReadSpec("total", "/large"),
        "unbound": ReadSpec("missing"),
    }
    destination = tmp_path / "book"
    async with snapshot_host(failures="problem") as host:
        with pytest.raises(HostError, match="HTTP 404"):
            await record(host, "book", destination, reads=reads)
        assert not destination.exists()
        await record(host, "book", destination, reads=reads, record_read_problems=True)

    recording = open_recording(destination)
    recording.verify()
    state = recording.state()
    assert state.read_names == ("good",)
    assert state.read("good").bytes == b"42"
    assert set(state.read_problem_names) == {"pointer", "format", "large"}
    pointer = state.read_problem("pointer")
    good = state.read_meta("good")
    assert pointer is not None and good is not None
    assert pointer.variable_id == "v1"
    assert pointer.pointer == "/missing"
    assert pointer.accept == ("application/json",)
    assert pointer.revision == good.revision
    assert pointer.problem.status == 404
    assert pointer.problem.detail == "The pointer selects no value."
    large = state.read_problem("large")
    assert large is not None and large.problem.status == 413
    with pytest.raises(RecordingError) as problem:
        state.read("format")
    assert problem.value.code == "read_problem"
    assert problem.value.problem is not None
    assert (problem.value.problem.type, problem.value.problem.status) == (
        "urn:example:problem:no-media",
        406,
    )


@pytest.mark.asyncio
async def test_a_recorded_problem_keeps_the_fix_in_its_detail(tmp_path: Path) -> None:
    destination = tmp_path / "book"
    async with snapshot_host(failures="problem") as host:
        await record(
            host,
            "book",
            destination,
            reads={"format": ReadSpec("total", accept=("image/png",))},
            record_read_problems=True,
        )

    with pytest.raises(RecordingError) as problem:
        open_recording(destination).state().read("format")

    assert problem.value.problem is not None
    assert problem.value.problem.detail == (
        'builtins:int has no representation as image/png. Fix: accept "application/json".'
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("pointer", "code", "status"),
    [("/changing", "nondeterministic", 409), ("/failing", "read-failed", 500)],
)
async def test_a_setup_failure_fails_the_capture_with_read_problems_recorded(
    tmp_path: Path, pointer: str, code: str, status: int
) -> None:
    destination = tmp_path / "book"
    async with snapshot_host(failures="problem") as host:
        with pytest.raises(HostError) as failure:
            await record(
                host,
                "book",
                destination,
                reads={
                    "pointer": ReadSpec("total", "/missing"),
                    "failing": ReadSpec("total", pointer),
                },
                record_read_problems=True,
            )
    assert (failure.value.code, failure.value.status) == (code, status)
    assert not destination.exists()


@pytest.mark.asyncio
async def test_record_read_problems_requires_a_structured_host_answer(tmp_path: Path) -> None:
    destination = tmp_path / "book"
    async with snapshot_host(failures="plain") as host:
        with pytest.raises(HostError, match="HTTP 404"):
            await record(
                host,
                "book",
                destination,
                reads={"pointer": ReadSpec("total", "/missing")},
                record_read_problems=True,
            )
    assert not destination.exists()


@pytest.mark.asyncio
async def test_failed_extension_keeps_the_last_recording(tmp_path: Path) -> None:
    async def fail(context: ExtensionContext):
        context.media(b"unfinished", "text/plain")
        raise RuntimeError("render failed")

    target = tmp_path / "book"
    async with snapshot_host() as host:
        await record(host, "book", target)
        previous = (target / "recording.json").read_bytes()
        with pytest.raises(RuntimeError, match="render failed"):
            await record(host, "book", target, extend_state=fail, replace=True)
    assert (target / "recording.json").read_bytes() == previous
    assert not list((target / "media").iterdir())


@pytest.mark.asyncio
async def test_total_byte_limit_counts_the_published_closure(tmp_path: Path) -> None:
    async def draft(context: ExtensionContext) -> dict[str, Extension]:
        context.media(bytes(4096), "application/octet-stream")
        return {"org.example.report": Extension(data={"draft": False}, media={})}

    async with snapshot_host() as host:
        published = await record(
            host,
            "book",
            tmp_path / "book",
            extend_state=draft,
            limits=RecordingLimits(total_bytes=4096),
        )
    published.verify()
    assert not list((tmp_path / "book" / "media").iterdir())


@pytest.mark.asyncio
async def test_closure_over_the_total_byte_limit_keeps_the_last_recording(tmp_path: Path) -> None:
    async def poster(context: ExtensionContext) -> dict[str, Extension]:
        media = context.media(bytes(4096), "application/octet-stream")
        return {"org.example.report": Extension(data={}, media={"poster": media})}

    target = tmp_path / "book"
    async with snapshot_host() as host:
        await record(host, "book", target)
        previous = (target / "recording.json").read_bytes()
        with pytest.raises(RecordingError, match="total byte limit"):
            await record(
                host,
                "book",
                target,
                extend_state=poster,
                limits=RecordingLimits(total_bytes=4096),
                replace=True,
            )
    assert (target / "recording.json").read_bytes() == previous


@pytest.mark.asyncio
async def test_parent_sync_warning_preserves_the_published_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(path: Path):
        raise OSError("parent sync failed")

    monkeypatch.setattr("marimo_export.delivery._sync_directory", fail)
    async with snapshot_host() as host:
        with pytest.warns(RecordingPublicationWarning):
            published = await record(host, "book", tmp_path / "book")
    published.verify()


@pytest.mark.application
@pytest.mark.asyncio
async def test_record_chart_states_with_application_media(tmp_path: Path) -> None:
    folder = tmp_path / "project"
    folder.mkdir()
    source = folder / "chart.py"
    source.write_text(
        """import marimo
app = marimo.App()

@app.cell
def _():
    import marimo as mo
    return (mo,)

@app.cell
def _(mo):
    count = mo.ui.slider(1, 4, value=2)
    count
    return (count,)

@app.cell
def _(count):
    total = count.value * 3
    payload = {"result": total} if count.value == 2 else {}
    total
    return total, payload
""",
        encoding="utf-8",
    )

    async def render(context: ExtensionContext) -> dict[str, Extension]:
        number = context.inputs["count"]
        poster = context.media(f"count {number}".encode(), "text/plain")
        return {"org.example.report": Extension(data={"count": number}, media={"poster": poster})}

    async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (notebook,),
    ):
        await host.start(notebook)
        await host.run_cells(notebook)
        await record(
            host,
            notebook,
            tmp_path / "recorded",
            states=StateSpace(
                default_state="current", states={"current": {}}, matrix={"count": [2, 4]}
            ),
            reads={
                "total": ReadSpec("total", accept=("application/json",)),
                "conditional": ReadSpec("payload", "/result", accept=("application/json",)),
            },
            record_read_problems=True,
            extend_state=render,
        )
        variables = await host.snapshot(notebook, kinds=("variable",))
        result_id = next(
            e.data["variable"]["id"]
            for e in variables
            if e.kind == "variable" and e.data["variable"]["name"] == "total"
        )
        restored = await host.read_value(notebook, result_id, accept=("application/json",))
        assert isinstance(restored.content, ValueMedia) and restored.content.data == "6"
    recording = open_recording(tmp_path / "recorded")
    recording.verify()
    assert len(recording.states) == 2
    assert recording.state().read("total").bytes == b"6"
    assert recording.state().read("conditional").bytes == b"6"
    changed = recording.state({"count": 4})
    assert changed.read("total").bytes == b"12"
    conditional = changed.read_problem("conditional")
    assert conditional is not None
    assert conditional.problem.status == 404
    assert conditional.problem.type == "urn:marimo:problem:not-found"
    report = changed.extension("org.example.report")
    assert report is not None and report.media("poster").bytes == b"count 4"


@pytest.mark.asyncio
async def test_record_notebook_rejects_an_in_place_host(tmp_path: Path) -> None:
    notebook = tmp_path / "analysis.py"
    notebook.touch()
    with pytest.raises(TypeError):
        await record_notebook(notebook, tmp_path / "recording", copy=False)  # pyrefly: ignore[unexpected-keyword]
