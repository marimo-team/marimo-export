from __future__ import annotations

import ast
import base64
import contextlib
import json
from collections import defaultdict
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from anyio.from_thread import start_blocking_portal
from external_adapters import VALUE_READ as _READ
from external_adapters import StudioStyleAdapter
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule
from marimo_export.host import (
    HostCapabilities,
    HostClient,
    HostError,
    HostEvent,
    MediaHandle,
    Revision,
    ValueMedia,
)
from marimo_export.host import _marimo_values as _values
from marimo_export.host.experimental import PythonScratchValueReader
from marimo_export.values import ReadSpec, Rules, Transform


def _events(scope: str, offered: list[str], granted: list[str]) -> bytes:
    rows = [
        ("host", {"host": {"id": "h", "operations": offered}}),
        ("notebook", {"notebook": {"id": scope, "operations": granted}}),
        ("ready", {}),
    ]
    return b"".join(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode() for name, data in rows)


@pytest.mark.asyncio
async def test_native_read_forwards_revision_handle_and_fetches_its_media() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/events"):
            return httpx.Response(
                200,
                content=_events("n", [_READ], [_READ]),
                headers={"content-type": "text/event-stream"},
            )
        if request.url.path.endswith("/variables/v/value"):
            assert request.url.params["pointer"] == "/rows"
            assert request.url.params["accept"] == "application/octet-stream"
            return httpx.Response(
                200,
                json={
                    "variable_id": "v",
                    "revision": {"execution_id": "e", "update": 2},
                    "value": {
                        "kind": "handle",
                        "media_id": "blob",
                        "mimetype": "application/octet-stream",
                        "size": 4,
                    },
                },
            )
        assert request.url.path.endswith("/media/blob")
        return httpx.Response(
            200, content=b"data", headers={"content-type": "application/octet-stream"}
        )

    async with HostClient(
        "http://localhost/api/marimo/v1",
        "token",
        transport=httpx.MockTransport(serve),
        adapters=(StudioStyleAdapter(),),
    ) as host:
        result = await host.read_value(
            "n", "v", pointer="/rows", accept=("application/octet-stream",)
        )
        assert result.revision == Revision("e", 2)
        assert isinstance(result.content, MediaHandle)
        assert await host.read_media("n", result.content) == b"data"


@pytest.mark.asyncio
async def test_read_denied_by_notebook_cannot_use_its_scratch_permission() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path.endswith("/events")
        return httpx.Response(
            200,
            content=_events("n", [_READ, "runtime.execute"], ["runtime.execute"]),
            headers={"content-type": "text/event-stream"},
        )

    async with HostClient(
        "http://localhost/api/marimo/v1",
        "token",
        transport=httpx.MockTransport(serve),
        adapters=(StudioStyleAdapter(),),
    ) as host:
        with pytest.raises(HostError) as error:
            await host.read_value("n", "v")
        assert error.value.code == "forbidden"


class Scratch:
    def __init__(self, host: HostClient, patch: pytest.MonkeyPatch) -> None:
        self.row: dict[str, Any] = {
            "id": "v",
            "name": "portfolio",
            "revision": {"execution_id": "owner", "update": 0},
        }
        self.variable: Any = {"open/price": 21}
        self.before_run = None
        self.after_run = None
        self.runs = 0
        self.output: Any = None
        self.outcome = "succeeded"
        self.key = ""
        patch.setattr(host, "execute", self.execute)
        patch.setattr(host, "events", self.events)
        patch.setattr(host, "capabilities", self.capabilities)

    async def capabilities(self, notebook: str) -> HostCapabilities:
        return HostCapabilities(frozenset({"runtime.execute"}), frozenset({"runtime.execute"}))

    async def execute(self, notebook: str, code: str, *, key: str) -> dict[str, Any]:
        self.key = key
        self.runs += 1
        body = ast.parse(code)
        expression = body.body.pop()
        assert isinstance(expression, ast.Expr)
        ns = {"portfolio": self.variable}
        exec(compile(body, "scratch", "exec"), ns)
        self.output = eval(compile(ast.Expression(expression.value), "scratch", "eval"), ns)
        return {"id": str(self.runs), "runtime_id": "rt"}

    @asynccontextmanager
    async def events(
        self, notebook: str, *, kinds: tuple[str, ...], max_event_bytes: int = 40 * 1024 * 1024
    ) -> AsyncGenerator[AsyncIterator[HostEvent], None]:
        async def stream() -> AsyncIterator[HostEvent]:
            yield HostEvent("runtime", {"runtime": {"id": "rt", "state": {"status": "ready"}}})
            yield HostEvent("variable", {"variable": self.row})
            yield HostEvent("ready", {})
            if "run" not in kinds:
                return
            if self.before_run:
                self.before_run()
                yield HostEvent("variable", {"variable": self.row})
            run_id = str(self.runs)
            yield HostEvent(
                "run",
                {"request_id": self.key, "run": {"id": run_id, "state": {"status": "running"}}},
            )
            yield HostEvent(
                "execution",
                {
                    "request_id": self.key,
                    "execution": {"id": "scratch", "run_id": run_id, "cell_id": None},
                },
            )
            mime, data = self.output._mime_()
            yield HostEvent(
                "output",
                {
                    "request_id": self.key,
                    "output": {
                        "execution_id": "scratch",
                        "media": {"mimetype": mime, "data": data},
                    },
                },
            )
            yield HostEvent(
                "run",
                {
                    "request_id": self.key,
                    "run": {
                        "id": run_id,
                        "state": {"status": "completed", "outcome": {"kind": self.outcome}},
                    },
                },
            )

        yield stream()
        if self.after_run:
            self.after_run()


@pytest.mark.asyncio
async def test_json_pointer_read_is_stamped_at_scratch_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with HostClient("http://localhost/api/marimo/v1", "token") as host:
        scratch = Scratch(host, monkeypatch)
        reader = PythonScratchValueReader(host)

        def update():
            scratch.row["revision"]["update"] = 3

        scratch.before_run = update
        result = await reader.read("n", "v", pointer="/open~1price", accept=("application/json",))
        assert result.revision == Revision("owner", 3)
        assert result.content == ValueMedia("application/json", "21")


@pytest.mark.asyncio
async def test_sliced_read_restarts_on_update_and_handle_expires(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_values, "_SLICE", 4)
    monkeypatch.setattr(_values, "_EMBED", 5)
    async with HostClient("http://localhost/api/marimo/v1", "token") as host:
        scratch = Scratch(host, monkeypatch)
        scratch.variable = "original"

        def edit_after_first_slice():
            if scratch.runs == 1:
                scratch.variable = "revised!"
                scratch.row["revision"]["update"] = 1

        scratch.after_run = edit_after_first_slice
        reader = PythonScratchValueReader(host)
        result = await reader.read("n", "v", accept=("application/json",))
        assert result.revision == Revision("owner", 1)
        assert isinstance(result.content, MediaHandle)
        assert await reader.read_media("n", result.content) == b'"revised!"'
        scratch.row["revision"]["update"] = 2
        with pytest.raises(HostError) as error:
            await reader.read_media("n", result.content)
        assert error.value.code == "not-found"


def test_reading_a_missing_mapping_key_preserves_the_notebook_value() -> None:
    from marimo_export.host import build_read_code

    counts: defaultdict[str, int] = defaultdict(int, {"existing": 4})
    body = ast.parse(build_read_code({"name": "counts", "tokens": ["missing"], "nonce": "read"}))
    expression = body.body.pop()
    assert isinstance(expression, ast.Expr)
    namespace: dict[str, Any] = {"counts": counts}
    exec(compile(body, "scratch", "exec"), namespace)
    result = eval(compile(ast.Expression(expression.value), "scratch", "eval"), namespace)
    assert json.loads(result.text)["code"] == "not-found"
    assert dict(counts) == {"existing": 4}


def _read_program(
    namespace: dict[str, Any],
    request: dict[str, Any],
    transform: Transform | None = None,
    rules: tuple[Rules, ...] = (),
) -> Any:
    from marimo_export.host import build_read_code

    defaults = {"nonce": "read", "tokens": [], "accept": [], "size": None}
    limits = {"limit": 1 << 20, "start": 0, "slice": 1 << 20}
    code = build_read_code({**defaults, **limits, **request}, transform, rules)
    body = ast.parse(code)
    expression = body.body.pop()
    assert isinstance(expression, ast.Expr)
    exec(compile(body, "scratch", "exec"), namespace)
    result = eval(compile(ast.Expression(expression.value), "scratch", "eval"), namespace)
    if not hasattr(result, "text"):
        return result
    envelope = json.loads(result.text)
    if envelope["kind"] == "bytes":
        envelope["data"] = base64.b64decode(envelope["data"])
    return envelope


def test_the_read_program_applies_the_transform_after_the_pointer(tmp_path: Path) -> None:
    source = tmp_path / "views.py"
    source.write_text("def top(rows):\n    return sorted(rows, reverse=True)[:2]\n", "utf-8")
    namespace: dict[str, Any] = {"report": {"rows": [3, 9, 4]}}
    request = {"name": "report", "tokens": ["rows"], "accept": ["application/json"]}

    from_file = _read_program(namespace, request, Transform.from_file(source, "top"))
    inline = _read_program(namespace, request, Transform("lambda rows: len(rows)"))

    assert from_file["data"] == b"[9,4]"
    assert inline["data"] == b"3"
    assert namespace["report"] == {"rows": [3, 9, 4]}


def test_the_read_program_represents_with_rules_from_source() -> None:
    import datetime

    rules = Rules(
        "def register(rules):\n    rules.data('datetime:date', lambda day: day.strftime('%d/%m'))\n"
    )
    namespace: dict[str, Any] = {"days": [datetime.date(2026, 1, 2)]}

    answer = _read_program(
        namespace, {"name": "days", "accept": ["application/json"]}, None, (rules,)
    )

    assert answer["data"] == b'["02/01"]'


def test_a_json_read_answers_data_and_a_display_read_answers_the_value() -> None:
    import dataclasses

    @dataclasses.dataclass
    class Reading:
        sensor: str

        def _repr_json_(self) -> object:
            return {"display": self.sensor}

    reading = Reading("t1")
    namespace: dict[str, Any] = {"reading": reading}

    data = _read_program(namespace, {"name": "reading", "accept": ["application/json"]})

    assert data["data"] == b'{"sensor":"t1"}'
    assert _read_program(namespace, {"name": "reading", "accept": ["*/*"]}) is reading
    assert _read_program(namespace, {"name": "reading", "accept": []}) is reading


def test_a_raising_transform_names_its_file_and_line(tmp_path: Path) -> None:
    source = tmp_path / "views.py"
    source.write_text("def top(rows):\n    raise ValueError('no rows')\n", "utf-8")

    answer = _read_program(
        {"rows": []},
        {"name": "rows", "accept": ["application/json"]},
        Transform.from_file(source, "top"),
    )

    assert answer["code"] == "read-failed"
    assert answer["message"] == f"The transform raised ValueError: no rows ({source}, line 2)."


@pytest.mark.parametrize(
    "transform",
    [Transform("lambda rows:"), Transform("rows = 1", "missing"), Transform("1")],
)
def test_transform_source_that_cannot_run_is_an_invalid_request(transform: Transform) -> None:
    answer = _read_program(
        {"rows": []}, {"name": "rows", "accept": ["application/json"]}, transform
    )

    assert answer["code"] == "invalid-request"


def test_a_nondeterministic_transform_names_its_source_within_one_read(tmp_path: Path) -> None:
    source = tmp_path / "views.py"
    source.write_text("import uuid\n\ndef stamp(rows):\n    return uuid.uuid4().hex\n", "utf-8")

    answer = _read_program(
        {"rows": [1]},
        {"name": "rows", "accept": ["application/json"]},
        Transform.from_file(source, "stamp"),
    )

    assert answer["code"] == "nondeterministic"
    assert f"The transform in {source}" in answer["message"]


def test_rules_that_capture_state_when_they_register_are_nondeterministic(
    tmp_path: Path,
) -> None:
    source = tmp_path / "rules.py"
    source.write_text(
        "import uuid\n\n"
        "def register(rules):\n"
        "    stamp = uuid.uuid4().hex\n"
        "    rules.media(list, 'application/json', lambda value: stamp)\n",
        "utf-8",
    )

    answer = _read_program(
        {"rows": [1]},
        {"name": "rows", "accept": ["application/json"]},
        Transform("lambda rows: rows[:1]"),
        (Rules.from_file(source),),
    )

    assert answer["code"] == "nondeterministic"
    assert f"The rules in {source}" in answer["message"]


@pytest.mark.parametrize("accept", [[], ["*/*"], ["image/png", "*/*"]])
def test_a_nondeterministic_transform_of_a_display_read_is_nondeterministic(
    accept: list[str],
) -> None:
    answer = _read_program(
        {"rows": [1]},
        {"name": "rows", "accept": accept},
        Transform("lambda rows: __import__('uuid').uuid4().hex"),
    )

    assert answer["code"] == "nondeterministic"
    assert "The transform in <transform>" in answer["message"]


def test_a_raising_rule_fails_the_read_before_the_display_fallback() -> None:
    rules = Rules("def register(rules):\n    rules.media(str, 'text/plain', lambda text: 1 / 0)\n")

    answer = _read_program(
        {"note": "x"}, {"name": "note", "accept": ["text/plain", "*/*"]}, None, (rules,)
    )

    assert answer["code"] == "read-failed"
    assert "ZeroDivisionError" in answer["message"]


def test_a_representation_over_the_limit_leaves_the_next_accepted_type() -> None:
    namespace: dict[str, Any] = {"note": "x" * 64}
    request = {"name": "note", "accept": ["application/json", "text/plain"], "limit": 65}

    answer = _read_program(namespace, request)

    assert (answer["mimetype"], answer["data"]) == ("text/plain", b"x" * 64)


def test_every_representation_over_the_limit_names_the_types_and_a_fix() -> None:
    namespace: dict[str, Any] = {"note": "x" * 64}
    request = {"name": "note", "accept": ["application/json", "text/plain"], "limit": 10}

    answer = _read_program(namespace, request)

    assert answer["code"] == "too-large"
    assert answer["available"] == ["application/json", "text/plain"]
    assert "max_bytes" in answer["fix"]


@pytest.mark.asyncio
async def test_a_failed_conversion_is_a_problem_with_its_path_and_fix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Owner:
        def __init__(self) -> None:
            self.name = "Ada"

    async with HostClient("http://localhost/api/marimo/v1", "token") as host:
        scratch = Scratch(host, monkeypatch)
        scratch.variable = {"owner": Owner()}
        reader = PythonScratchValueReader(host)

        with pytest.raises(HostError) as raised:
            await reader.read("n", "v", accept=("application/json",))

    problem = raised.value.problem
    assert problem is not None
    assert raised.value.status == problem["status"]
    name = f"{Owner.__module__}:{Owner.__qualname__}"
    assert {key: problem[key] for key in ("status", "path", "value_type", "accept", "fix")} == {
        "status": 406,
        "path": "/owner",
        "value_type": name,
        "accept": ["application/json"],
        "fix": f'rules.data("{name}", lambda value: {{"name": value.name}})',
    }
    detail = str(problem["detail"])
    assert "/owner" in detail and "rules.data(" in detail


@pytest.mark.asyncio
async def test_a_nondeterministic_transform_is_reported_apart_from_a_value_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_values, "_SLICE", 4)
    async with HostClient("http://localhost/api/marimo/v1", "token") as host:
        scratch = Scratch(host, monkeypatch)
        reader = PythonScratchValueReader(host)
        transform = Transform("lambda value: __import__('uuid').uuid4().hex")

        with pytest.raises(HostError) as raised:
            await reader.read("n", "v", transform=transform, accept=("application/json",))
        steady = await reader.read(
            "n", "v", transform=Transform("lambda value: 'x' * 9"), accept=("application/json",)
        )

    assert raised.value.code == "nondeterministic"
    assert scratch.runs == 1 + 3
    assert isinstance(steady.content, MediaHandle) or steady.content.data == '"xxxxxxxxx"'


@pytest.mark.asyncio
async def test_a_reader_refuses_a_transform_in_a_language_it_cannot_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with HostClient("http://localhost/api/marimo/v1", "token") as host:
        Scratch(host, monkeypatch)
        reader = PythonScratchValueReader(host)
        with pytest.raises(HostError) as raised:
            await reader.read("n", "v", transform=Transform("x => x", language="javascript"))

    assert raised.value.code == "unsupported-operation"


@pytest.mark.asyncio
async def test_large_forwarded_handle_respects_the_requested_member_budget() -> None:
    length = 64 * 1024 * 1024 + 1

    def serve(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/events"):
            return httpx.Response(
                200,
                content=_events("n", [_READ], [_READ]),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "variable_id": "v",
                "revision": {"execution_id": "e", "update": 0},
                "value": {
                    "kind": "handle",
                    "media_id": "table",
                    "mimetype": "application/vnd.apache.arrow.stream",
                    "size": length,
                },
            },
        )

    async with HostClient(
        "http://localhost/api/marimo/v1",
        "token",
        transport=httpx.MockTransport(serve),
        adapters=(StudioStyleAdapter(),),
    ) as host:
        with pytest.raises(HostError) as error:
            await host.read_value("n", "v")
        assert error.value.code == "too-large"
        read = await host.read_value("n", "v", max_bytes=length)
        assert isinstance(read.content, MediaHandle)
        assert read.content.size == length
        with pytest.raises(HostError) as error:
            await host.read_media("n", read.content)
        assert error.value.code == "too-large"


@pytest.mark.asyncio
async def test_emulated_media_enforces_the_encoded_value_byte_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with HostClient("http://localhost/api/marimo/v1", "token") as host:
        scratch = Scratch(host, monkeypatch)
        scratch.variable = "π"
        reader = PythonScratchValueReader(host)
        with pytest.raises(HostError) as error:
            await reader.read("n", "v", accept=("application/json",), max_bytes=3)
        assert error.value.code == "too-large"
        read = await reader.read("n", "v", accept=("application/json",), max_bytes=4)
        assert read.content == ValueMedia("application/json", '"π"')


@pytest.mark.asyncio
async def test_inline_binary_media_limit_applies_to_the_decoded_bytes() -> None:
    encoded = "YWI="

    def serve(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/events"):
            return httpx.Response(
                200,
                content=_events("n", [_READ], [_READ]),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "variable_id": "v",
                "revision": {"execution_id": "e", "update": 0},
                "value": {
                    "kind": "media",
                    "media": {"mimetype": "application/octet-stream", "data": encoded},
                },
            },
        )

    async with HostClient(
        "http://localhost/api/marimo/v1",
        "token",
        transport=httpx.MockTransport(serve),
        adapters=(StudioStyleAdapter(),),
    ) as host:
        read = await host.read_value("n", "v", max_bytes=2)
        assert read.content == ValueMedia("application/octet-stream", encoded)
        with pytest.raises(HostError) as error:
            await host.read_value("n", "v", max_bytes=1)
        assert error.value.code == "too-large"
        encoded = ""
        read = await host.read_value("n", "v", max_bytes=0)
        assert read.content == ValueMedia("application/octet-stream", "")


@pytest.mark.asyncio
async def test_snapshot_applies_independent_event_and_retained_byte_budgets() -> None:
    def serve(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=b"event: ready\ndata: {}\n\n",
        )

    async with HostClient(
        "http://localhost/api/marimo/v1",
        "token",
        transport=httpx.MockTransport(serve),
        adapters=(StudioStyleAdapter(),),
    ) as host:
        assert (await host.snapshot(max_bytes=2))[0].kind == "ready"
        with pytest.raises(HostError) as error:
            await host.snapshot(max_bytes=1)
        assert error.value.code == "too-large"
        async with host.catalog_events(max_event_bytes=10) as stream:
            with pytest.raises(HostError, match="10-byte limit") as error:
                await anext(stream)
            assert error.value.code == "too-large"


class HeldMediaMachine(RuleBasedStateMachine):
    """Emulated reads hold large media for handles within one byte budget."""

    def __init__(self) -> None:
        super().__init__()
        self.patch = pytest.MonkeyPatch()
        self.patch.setattr(_values, "_SLICE", 8)
        self.patch.setattr(_values, "_EMBED", 4)
        self.patch.setattr(_values, "_HELD_LIMIT", 24)
        self.portal_context = start_blocking_portal()
        self.portal = self.portal_context.__enter__()
        self.host = HostClient("http://localhost/api/marimo/v1", "token")
        self.scratch = Scratch(self.host, self.patch)
        self.reader = PythonScratchValueReader(self.host)
        self.scratch.variable = ""
        self.closed = False

    @rule(length=st.integers(0, 30))
    def author_assigns(self, length: int) -> None:
        self.scratch.variable = "a" * length
        self.scratch.row["revision"]["update"] += 1

    @precondition(lambda self: not self.closed)
    @rule()
    def read(self) -> None:
        expected = self.scratch.variable

        async def read() -> None:
            result = await self.reader.read("n", "v", accept=("application/json",))
            content = result.content
            if isinstance(content, MediaHandle):
                assert json.loads(await self.reader.read_media("n", content)) == expected
            else:
                assert json.loads(content.data) == expected

        self.portal.call(read)

    @precondition(lambda self: not self.closed)
    @rule()
    def close_during_read(self) -> None:
        self.scratch.variable = "a" * 10
        original = self.scratch.execute

        async def race() -> None:
            entered, release = anyio.Event(), anyio.Event()

            async def held_execute(notebook: str, code: str, *, key: str) -> dict[str, Any]:
                entered.set()
                await release.wait()
                return await original(notebook, code, key=key)

            self.patch.setattr(self.host, "execute", held_execute)

            async def read() -> None:
                with contextlib.suppress(HostError):
                    await self.reader.read("n", "v", accept=("application/json",))

            async with anyio.create_task_group() as group:
                group.start_soon(read)
                await entered.wait()
                await self.host.aclose()
                release.set()

        self.portal.call(race)
        self.closed = True

    @invariant()
    def held_media_fits_the_budget(self) -> None:
        held = self.reader._store.items
        assert sum(len(item.data) for item in held.values()) <= _values._HELD_LIMIT
        if self.closed:
            assert not held

    def teardown(self) -> None:
        self.portal.call(self.host.aclose)
        self.portal_context.__exit__(None, None, None)
        self.patch.undo()


HeldMediaMachine.TestCase.settings = settings(max_examples=50, deadline=None)
test_held_media_stays_within_its_budget_and_ends_at_close = HeldMediaMachine.TestCase


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("transform", "code", "status"),
    [
        (Transform("lambda value: (1"), "invalid-request", 400),
        (Transform("lambda value: 1 / 0"), "read-failed", 500),
        (Transform("lambda value: __import__('uuid').uuid4().hex"), "nondeterministic", 409),
    ],
)
async def test_a_failed_read_is_a_problem_with_the_status_of_its_kind(
    monkeypatch: pytest.MonkeyPatch, transform: Transform, code: str, status: int
) -> None:
    async with HostClient("http://localhost/api/marimo/v1", "token") as host:
        Scratch(host, monkeypatch)
        reader = PythonScratchValueReader(host)

        with pytest.raises(HostError) as raised:
            await reader.read("n", "v", transform=transform, accept=("application/json",))

    problem = raised.value.problem
    assert problem is not None
    assert (raised.value.code, raised.value.status) == (code, status)
    assert (problem["type"], problem["status"]) == (f"urn:marimo:problem:{code}", status)


@pytest.mark.parametrize(
    ("reads", "rules", "where"),
    [
        ({"rows": ReadSpec("rows", transform=Transform("lambda v: ("))}, (), "<transform>"),
        (
            {"rows": ReadSpec("rows", transform=Transform("def top(rows)\n", "top"))},
            (),
            "line 1",
        ),
        ({"rows": ReadSpec("rows")}, (Rules("def register(rules):\n  x = (\n"),), "<rules>"),
    ],
)
def test_the_scratch_reader_refuses_source_that_cannot_compile(
    reads: dict[str, ReadSpec], rules: tuple[Rules, ...], where: str
) -> None:
    reader = PythonScratchValueReader(HostClient("http://localhost/api/marimo/v1", "token"))

    with pytest.raises(HostError) as raised:
        reader.check(reads, rules)

    assert (raised.value.code, raised.value.status) == ("invalid-request", 400)
    assert where in str(raised.value)


@pytest.mark.asyncio
async def test_a_scratch_run_that_does_not_succeed_fails_the_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with HostClient("http://localhost/api/marimo/v1", "token") as host:
        scratch = Scratch(host, monkeypatch)
        scratch.outcome = "failed"
        reader = PythonScratchValueReader(host)

        with pytest.raises(HostError) as raised:
            await reader.read("n", "v", accept=("application/json",))

    problem = raised.value.problem
    assert problem is not None
    assert (raised.value.code, raised.value.status) == ("read-failed", 500)
    assert (problem["type"], problem["status"]) == ("urn:marimo:problem:read-failed", 500)
