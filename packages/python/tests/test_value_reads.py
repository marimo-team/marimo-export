from __future__ import annotations

import datetime
import io
import json
import sys
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from marimo_export import ReadSpec, Recording, RecordingError, Rules, StateSpace, Transform, read
from marimo_export.host import (
    HostClient,
    HostError,
    MarimoLauncher,
    MediaHandle,
    Revision,
    ValueRead,
    open_host,
)
from marimo_export.host import _marimo_values as scratch
from marimo_export.host.experimental import (
    AdapterContext,
    HostDrivers,
    PythonScratchValueReader,
    check_reads,
)
from marimo_export.recorder import record
from marimo_export.recording import SourceInfo

_ARROW = "application/vnd.apache.arrow.stream"
_URL = "http://127.0.0.1:2718/api/marimo/v1"
_NOTEBOOK = """import marimo

app = marimo.App()


@app.cell
def _():
    import dataclasses
    import datetime

    import pydantic

    class Order(pydantic.BaseModel):
        id: int
        placed: datetime.date

    orders = [
        Order(id=1, placed=datetime.date(2026, 1, 2)),
        Order(id=2, placed=datetime.date(2026, 1, 3)),
    ]

    @dataclasses.dataclass
    class Reading:
        sensor: str
        value: float

        def _repr_json_(self):
            return {"display": self.sensor}

    class Owner:
        def __init__(self):
            self.name = "Ada"

    reading = Reading("t1", 2.5)
    account = {"owner": Owner()}
    days = 7
    title = "Orders"
    return account, days, orders, reading, title


if __name__ == "__main__":
    app.run()
"""


@pytest_asyncio.fixture
async def notebook(tmp_path: Path) -> AsyncIterator[tuple[HostClient, str]]:
    source = tmp_path / "source"
    source.mkdir()
    path = source / "orders.py"
    path.write_text(_NOTEBOOK, encoding="utf-8")
    async with open_host(path, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (book,),
    ):
        await host.start(book)
        await host.run_cells(book)
        yield host, book


def _rows(data: bytes) -> list[dict[str, Any]]:
    import pyarrow as pa

    return pa.ipc.open_stream(io.BytesIO(data)).read_all().to_pylist()


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_live_read_answers_pydantic_models_as_json_and_arrow(
    notebook: tuple[HostClient, str],
) -> None:
    host, book = notebook
    rows = [{"id": 1, "placed": "2026-01-02"}, {"id": 2, "placed": "2026-01-03"}]

    info, media = await read(host, book, ReadSpec("orders", accept=("application/json",)))
    _, table = await read(host, book, ReadSpec("orders", accept=(_ARROW,)))

    assert media.json() == rows
    assert (info.variable, info.media.mimetype, info.media.size) == (
        "orders",
        "application/json",
        len(media.bytes),
    )
    assert table.mimetype == _ARROW
    assert _rows(table.bytes) == [
        {"id": 1, "placed": datetime.date(2026, 1, 2)},
        {"id": 2, "placed": datetime.date(2026, 1, 3)},
    ]


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_live_read_applies_file_and_inline_transforms(
    notebook: tuple[HostClient, str], tmp_path: Path
) -> None:
    host, book = notebook
    views = tmp_path / "views.py"
    views.write_text("def latest(orders):\n    return orders[-1]\n", encoding="utf-8")

    _, latest = await read(
        host,
        book,
        ReadSpec(
            "orders", transform=Transform.from_file(views, "latest"), accept=("application/json",)
        ),
    )
    _, count = await read(
        host,
        book,
        ReadSpec(
            "orders",
            transform=Transform("lambda orders: len(orders)"),
            accept=("application/json",),
        ),
    )

    assert latest.json() == {"id": 2, "placed": "2026-01-03"}
    assert count.json() == 2


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_live_json_read_answers_data_and_any_type_answers_display(
    notebook: tuple[HostClient, str],
) -> None:
    host, book = notebook

    data_info, data = await read(host, book, ReadSpec("reading", accept=("application/json",)))
    display_info, display = await read(host, book, ReadSpec("reading", accept=("*/*",)))

    assert data.json() == {"sensor": "t1", "value": 2.5}
    assert display.json() == {"display": "t1"}
    assert (data_info.accepted, display_info.accepted) == ("application/json", "*/*")
    assert display_info.media.mimetype == "application/json"


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_live_problem_names_the_path_and_a_rule_that_converts_it(
    notebook: tuple[HostClient, str],
) -> None:
    host, book = notebook
    spec = ReadSpec("account", accept=("application/json",))

    with pytest.raises(HostError) as raised:
        await read(host, book, spec)
    problem = raised.value.problem
    assert problem is not None
    assert (problem["path"], problem["accept"]) == ("/owner", ["application/json"])
    owner = str(problem["value_type"])
    assert owner.endswith(":Owner")
    assert problem["fix"] == f'rules.data("{owner}", lambda value: {{"name": value.name}})'

    rules = Rules(f"def register(rules):\n    rules.data({owner!r}, lambda value: value.name)\n")
    _, media = await read(host, book, spec, rules=[rules])
    assert media.json() == {"owner": "Ada"}


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_live_nondeterministic_transform_is_not_a_value_change(
    notebook: tuple[HostClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    host, book = notebook
    monkeypatch.setattr(scratch, "_SLICE", 8)
    spec = ReadSpec(
        "days",
        transform=Transform("lambda days: __import__('uuid').uuid4().hex"),
        accept=("application/json",),
    )

    with pytest.raises(HostError) as raised:
        await read(host, book, spec)

    assert raised.value.code == "nondeterministic"


class _NoCodeReader:
    """A value reader for a host that runs no caller code."""

    def __init__(self, inner: PythonScratchValueReader) -> None:
        self.inner = inner

    def check(self, reads: Mapping[str, ReadSpec], rules: Sequence[Rules]) -> None:
        check_reads(reads, rules)

    async def read(self, notebook_id: str, variable_id: str, **options: Any) -> ValueRead:
        return await self.inner.read(notebook_id, variable_id, **options)

    async def read_media(self, notebook_id: str, handle: MediaHandle, **options: Any) -> bytes:
        return await self.inner.read_media(notebook_id, handle, **options)


class _NoCodeAdapter:
    name = "test.no-code"
    priority = 10

    def bind(self, context: AdapterContext) -> HostDrivers:
        return HostDrivers(values=_NoCodeReader(PythonScratchValueReader(context.client)))


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_plan_with_a_transform_the_reader_cannot_run_changes_no_input(
    notebook: tuple[HostClient, str], tmp_path: Path
) -> None:
    host, book = notebook
    states = StateSpace(default_state="week", states={"week": {}, "month": {"days": 30}})
    days = ReadSpec("days", accept=("application/json",))
    before, _ = await read(host, book, days)

    with pytest.raises(HostError) as raised:
        await record(
            host,
            book,
            tmp_path / "recording",
            states=states,
            ordinary=("days",),
            outputs=(),
            widgets=False,
            reads={"days": ReadSpec("days", transform=Transform("lambda days: days * 2"))},
            adapters=(_NoCodeAdapter(),),
        )

    assert raised.value.code == "unsupported-operation"
    assert "'days'" in str(raised.value) and "python" in str(raised.value)
    assert not (tmp_path / "recording").exists()
    after, value = await read(host, book, days)
    assert after.revision == before.revision
    assert value.json() == 7


class _ObservedReader:
    """A value reader that answers with a chosen revision and records its expectation."""

    def __init__(
        self,
        answer: ValueRead,
        seen: dict[str, Revision | None],
        *,
        media: bytes | None = None,
    ) -> None:
        self.answer = answer
        self.seen = seen
        self.media = media

    def check(self, reads: Mapping[str, ReadSpec], rules: Sequence[Rules]) -> None:
        pass

    async def read(self, notebook_id: str, variable_id: str, **options: Any) -> ValueRead:
        self.seen[variable_id] = options.get("revision")
        return self.answer

    async def read_media(self, notebook_id: str, handle: MediaHandle, **options: Any) -> bytes:
        if self.media is None:
            raise AssertionError("stale reads must fail before the media fetch")
        return self.media


def _observed_host(variable: dict[str, Any]) -> HostClient:
    """A client whose variable snapshot holds `variable` and whose host serves no routes."""
    catalog = (
        'event: host\ndata: {"host": {"operations": []}}\n\n'
        "event: notebook\n"
        'data: {"notebook": {"id": "n", "project_id": "p", '
        '"path": "n.py", "operations": []}}\n\n'
        "event: ready\ndata: {}\n\n"
    )
    frames = (
        f"event: variable\ndata: {json.dumps({'variable': variable})}\n\n"
        "event: ready\ndata: {}\n\n"
    )

    def respond(request: httpx.Request) -> httpx.Response:
        notebook = request.url.path.startswith("/api/marimo/v1/notebooks/")
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=frames if notebook else catalog,
        )

    return HostClient(_URL, "grant", transport=httpx.MockTransport(respond))


@pytest.mark.asyncio
async def test_a_live_read_binds_the_observed_revision_and_checks_the_answer() -> None:
    seen: dict[str, Revision | None] = {}
    reader = _ObservedReader(
        ValueRead(
            "v-days",
            Revision("e1", 2),
            MediaHandle("media-1", "application/json", 1),
            "application/json",
        ),
        seen,
        media=b"7",
    )
    variable = {
        "id": "v-days",
        "name": "days",
        "revision": {"execution_id": "e1", "update": 2},
    }
    async with _observed_host(variable) as host:
        info, media = await read(host, "n", ReadSpec("days"), drivers=HostDrivers(values=reader))
    assert seen == {"v-days": Revision("e1", 2)}
    assert info.variable_id == "v-days"
    assert (info.revision.execution_id, info.revision.update) == ("e1", 2)
    assert media.bytes == b"7"


@pytest.mark.asyncio
async def test_a_live_read_refuses_an_invalid_snapshot_revision() -> None:
    seen: dict[str, Revision | None] = {}
    reader = _ObservedReader(
        ValueRead(
            "v-days",
            Revision("e1", 2),
            MediaHandle("media-1", "application/json", 1),
            "application/json",
        ),
        seen,
    )
    variable = {"id": "v-days", "name": "days", "revision": {"execution_id": "e1"}}
    async with _observed_host(variable) as host:
        with pytest.raises(HostError) as invalid:
            await read(host, "n", ReadSpec("days"), drivers=HostDrivers(values=reader))
    assert invalid.value.code == "invalid-response"
    assert seen == {}


@pytest.mark.asyncio
async def test_a_live_read_refuses_a_revision_that_moved_before_fetching_media() -> None:
    seen: dict[str, Revision | None] = {}
    reader = _ObservedReader(
        ValueRead(
            "v-days",
            Revision("e1", 3),
            MediaHandle("media-1", "application/json", 1),
            "application/json",
        ),
        seen,
    )
    variable = {
        "id": "v-days",
        "name": "days",
        "revision": {"execution_id": "e1", "update": 2},
    }
    async with _observed_host(variable) as host:
        with pytest.raises(HostError) as moved:
            await read(host, "n", ReadSpec("days"), drivers=HostDrivers(values=reader))
    assert moved.value.code == "conflict"
    assert seen == {"v-days": Revision("e1", 2)}


@pytest.mark.asyncio
async def test_a_live_read_refuses_a_reader_answer_for_another_variable() -> None:
    reader = _ObservedReader(
        ValueRead(
            "v-other",
            Revision("e1", 2),
            MediaHandle("media-1", "application/json", 1),
            "application/json",
        ),
        {},
    )
    variable = {
        "id": "v-days",
        "name": "days",
        "revision": {"execution_id": "e1", "update": 2},
    }
    async with _observed_host(variable) as host:
        with pytest.raises(HostError) as wrong:
            await read(host, "n", ReadSpec("days"), drivers=HostDrivers(values=reader))
    assert wrong.value.code == "conflict"
    assert "changed during the read" in str(wrong.value)


_RULES = (
    Rules("def register(rules):\n    rules.data('decimal:Decimal', float)\n"),
    Rules("def register(rules):\n    rules.data('fractions:Fraction', float)\n"),
)
_LATEST = Transform("lambda orders: orders[-1]")


async def _record_reads(host: HostClient, book: str, destination: Path) -> Recording:
    return await record(
        host,
        book,
        destination,
        outputs=(),
        widgets=False,
        record_read_problems=True,
        rules=_RULES,
        reads={
            "orders": ReadSpec("orders", accept=("application/json",)),
            "latest": ReadSpec("orders", transform=_LATEST, accept=("application/json",)),
            "reading": ReadSpec("reading", accept=("application/json",)),
            "display": ReadSpec("reading", accept=("*/*",)),
            "fallback": ReadSpec("reading", accept=("image/png", "*/*")),
            "account": ReadSpec("account", accept=("application/json", "text/plain")),
        },
    )


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_recording_keeps_the_accepted_entry_transform_and_rules_of_each_read(
    notebook: tuple[HostClient, str], tmp_path: Path
) -> None:
    host, book = notebook

    recording = await _record_reads(host, book, tmp_path / "recording")

    assert recording.provenance.rules == tuple(
        SourceInfo(rules.language, rules.sha256) for rules in _RULES
    )
    state = recording.state()
    orders, latest, display = (state.read_meta(name) for name in ("orders", "latest", "display"))
    assert orders is not None and latest is not None and display is not None
    assert (orders.accepted, orders.transform) == ("application/json", None)
    assert (latest.accepted, latest.transform) == (
        "application/json",
        SourceInfo("python", _LATEST.sha256),
    )
    assert (display.accepted, display.media.mimetype) == ("*/*", "application/json")
    fallback = state.read_meta("fallback")
    assert fallback is not None and fallback.accepted == "*/*"
    account = state.read_problem("account")
    assert account is not None
    assert (account.accept, account.problem.status) == (("application/json", "text/plain"), 406)


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_recording_replays_reads_by_their_accepted_entry(
    notebook: tuple[HostClient, str], tmp_path: Path
) -> None:
    host, book = notebook

    state = (await _record_reads(host, book, tmp_path / "recording")).state()

    assert state.read("reading", accept=["application/json"]).json() == {
        "sensor": "t1",
        "value": 2.5,
    }
    assert state.read("display", accept=["application/json", "*/*"]).json() == {"display": "t1"}
    assert state.read("latest", accept=["image/png", "application/json"]).json() == {
        "id": 2,
        "placed": "2026-01-03",
    }
    with pytest.raises(RecordingError) as refused:
        state.read("display", accept=["application/json"])
    assert (refused.value.code, refused.value.available) == ("not_acceptable", ("*/*",))
    with pytest.raises(RecordingError) as replayed:
        state.read("account", accept=["text/plain"])
    assert replayed.value.code == "read_problem"
    assert replayed.value.problem is not None and replayed.value.problem.status == 406


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_recorded_problem_keeps_its_fix(
    notebook: tuple[HostClient, str], tmp_path: Path
) -> None:
    host, book = notebook

    recording = await record(
        host,
        book,
        tmp_path / "recording",
        outputs=(),
        widgets=False,
        record_read_problems=True,
        reads={"title": ReadSpec("title", accept=("image/png",))},
    )

    with pytest.raises(RecordingError) as replayed:
        recording.state().read("title")
    problem = replayed.value.problem
    assert problem is not None and problem.status == 406
    assert problem.detail is not None and problem.detail.endswith('Fix: accept "text/plain".')


@pytest.mark.application
@pytest.mark.asyncio
async def test_a_nondeterministic_read_fails_the_capture(
    notebook: tuple[HostClient, str], tmp_path: Path
) -> None:
    host, book = notebook
    stamp = Transform("lambda days: __import__('uuid').uuid4().hex")

    with pytest.raises(HostError) as raised:
        await record(
            host,
            book,
            tmp_path / "recording",
            outputs=(),
            widgets=False,
            record_read_problems=True,
            reads={
                "title": ReadSpec("title", accept=("image/png",)),
                "stamp": ReadSpec("days", transform=stamp),
            },
        )

    assert (raised.value.code, raised.value.status) == ("nondeterministic", 409)
    assert not (tmp_path / "recording").exists()


_STAMPED = Rules(
    "import uuid\n\n"
    "def register(rules):\n"
    "    stamp = uuid.uuid4().hex\n"
    "    rules.media(int, 'application/json', lambda days: [days, stamp])\n"
)


@pytest.mark.application
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("spec", "rules"),
    [
        (ReadSpec("days", transform=Transform("lambda days: object()")), ()),
        (ReadSpec("days", accept=("application/json",)), (_STAMPED,)),
    ],
    ids=["display", "registered-state"],
)
async def test_a_live_read_reruns_the_whole_read_to_check_determinism(
    notebook: tuple[HostClient, str], spec: ReadSpec, rules: tuple[Rules, ...]
) -> None:
    host, book = notebook

    with pytest.raises(HostError) as raised:
        await read(host, book, spec, rules=rules)

    assert (raised.value.code, raised.value.status) == ("nondeterministic", 409)


@pytest.mark.application
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("variable", "accept", "source", "line"),
    [
        (
            "title",
            ("text/plain", "*/*"),
            "def register(rules):\n    rules.media(str, 'text/plain', lambda title: 1 / 0)\n",
            2,
        ),
        (
            "orders",
            ("application/json",),
            "def register(rules):\n"
            "    rules.media(list, 'application/json', rows)\n\n"
            "def rows(orders):\n"
            "    import marimo_export_absent_package\n",
            5,
        ),
    ],
    ids=["before-display", "import-error"],
)
async def test_a_live_rule_failure_fails_the_read_naming_its_source(
    notebook: tuple[HostClient, str],
    tmp_path: Path,
    variable: str,
    accept: tuple[str, ...],
    source: str,
    line: int,
) -> None:
    host, book = notebook
    path = tmp_path / "rules.py"
    path.write_text(source, encoding="utf-8")

    with pytest.raises(HostError) as raised:
        await read(host, book, ReadSpec(variable, accept=accept), rules=[Rules.from_file(path)])

    assert (raised.value.code, raised.value.status) == ("read-failed", 500)
    assert f"({path}, line {line})" in str(raised.value)


@pytest.mark.application
@pytest.mark.asyncio
async def test_rules_that_cannot_compile_fail_before_any_input_changes(
    notebook: tuple[HostClient, str], tmp_path: Path
) -> None:
    host, book = notebook
    rules = tmp_path / "rules.py"
    rules.write_text("def register(rules)\n    pass\n", encoding="utf-8")
    days = ReadSpec("days", accept=("application/json",))
    before, _ = await read(host, book, days)

    with pytest.raises(HostError) as raised:
        await record(
            host,
            book,
            tmp_path / "recording",
            states=StateSpace(default_state="month", states={"month": {"days": 30}}),
            ordinary=("days",),
            outputs=(),
            widgets=False,
            reads={"days": days},
            rules=(Rules.from_file(rules),),
        )

    assert (raised.value.code, raised.value.status) == ("invalid-request", 400)
    assert f"{rules} has a syntax error on line 1" in str(raised.value)
    after, value = await read(host, book, days)
    assert after.revision == before.revision
    assert value.json() == 7
