from __future__ import annotations

import ast
import json
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from marimo_export.host import _values
from marimo_export.host._client import HostCapabilities, HostClient, HostError, HostEvent
from marimo_export.host._values import MediaHandle, Revision, ValueMedia

_READ = "studio.variable.read"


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
        "http://localhost/api/marimo/v1", "token", transport=httpx.MockTransport(serve)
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
        "http://localhost/api/marimo/v1", "token", transport=httpx.MockTransport(serve)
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
        self.key = ""
        patch.setattr(host, "execute", self.execute)
        patch.setattr(host, "events", self.events)
        patch.setattr(host, "capabilities", self.capabilities)

    async def capabilities(self, notebook: str) -> HostCapabilities:
        return HostCapabilities(
            frozenset({"runtime.execute"}), frozenset({"runtime.execute"}), frozenset({_READ})
        )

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
    ) -> AsyncIterator[AsyncIterator[HostEvent]]:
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
                        "state": {"status": "completed", "outcome": {"kind": "succeeded"}},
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

        def update():
            scratch.row["revision"]["update"] = 3

        scratch.before_run = update
        result = await host.read_value(
            "n", "v", pointer="/open~1price", accept=("application/json",)
        )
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
        result = await host.read_value("n", "v", accept=("application/json",))
        assert result.revision == Revision("owner", 1)
        assert isinstance(result.content, MediaHandle)
        assert await host.read_media("n", result.content) == b'"revised!"'
        scratch.row["revision"]["update"] = 2
        with pytest.raises(HostError) as error:
            await host.read_media("n", result.content)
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
        "http://localhost/api/marimo/v1", "token", transport=httpx.MockTransport(serve)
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
        with pytest.raises(HostError) as error:
            await host.read_value("n", "v", accept=("application/json",), max_bytes=3)
        assert error.value.code == "too-large"
        read = await host.read_value("n", "v", accept=("application/json",), max_bytes=4)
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
        "http://localhost/api/marimo/v1", "token", transport=httpx.MockTransport(serve)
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
        "http://localhost/api/marimo/v1", "token", transport=httpx.MockTransport(serve)
    ) as host:
        assert (await host.snapshot(max_bytes=2))[0].kind == "ready"
        with pytest.raises(HostError) as error:
            await host.snapshot(max_bytes=1)
        assert error.value.code == "too-large"
        async with host.events(max_event_bytes=10) as stream:
            with pytest.raises(HostError, match="10-byte limit") as error:
                await anext(stream)
            assert error.value.code == "too-large"
