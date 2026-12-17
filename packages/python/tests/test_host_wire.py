from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from itertools import count
from pathlib import Path

import anyio
import httpx
import pytest
from external_adapters import VALUE_READ, WIDGET_SEND, StudioStyleAdapter
from marimo_export.host import HostClient, HostError
from marimo_export.host.experimental import (
    DeniedDriver,
    MarimoWidgetDriver,
    UnsupportedDriver,
    require_driver,
    resolve_drivers,
)

_URL = "http://127.0.0.1:2718/project/api/marimo/v1"
# A host reports absolute native paths, which carry a drive on Windows.
_ROOT = Path("/work").resolve()


def event(kind: str, data: dict, cursor: str | None = None) -> bytes:
    prefix = f"id: {cursor}\n" if cursor else ""
    return f"{prefix}event: {kind}\ndata: {json.dumps(data)}\n\n".encode()


def stream(*chunks: bytes) -> httpx.Response:
    return httpx.Response(
        200, content=b"".join(chunks), headers={"Content-Type": "text/event-stream"}
    )


def catalog(offered: Sequence[str], served: Sequence[str]) -> httpx.Response:
    return stream(
        event("host", {"host": {"operations": offered}}),
        event("project", {"project": {"id": "p", "root": str(_ROOT)}}),
        event(
            "notebook",
            {"notebook": {"id": "n", "project_id": "p", "path": "book.py", "operations": served}},
        ),
        event(
            "runtime", {"runtime": {"id": "r", "notebook_id": "n", "state": {"status": "ready"}}}
        ),
        event("ready", {}, "a-19"),
    )


@pytest.mark.asyncio
async def test_advertised_operation_denied_by_notebook_stays_denied() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/events") and request.method == "GET"
        return catalog(
            ["runtime.execute", "notebook.emit", VALUE_READ, WIDGET_SEND],
            ["runtime.execute"],
        )

    async with HostClient(
        _URL,
        "host",
        access_token="editor",
        transport=httpx.MockTransport(respond),
        adapters=(StudioStyleAdapter(),),
    ) as host:
        caps = await host.capabilities("n")
        assert caps.offered == {"runtime.execute", "notebook.emit", VALUE_READ, WIDGET_SEND}
        assert caps.permitted == {"runtime.execute"}
        with pytest.raises(HostError, match="permit") as raised:
            await host.emit("n", "example.message", {"count": 1})
        assert raised.value.code == "forbidden"
        # The denied value read does not fall back to marimo's permitted scratch read.
        assert isinstance((await resolve_drivers(host, "n")).values, DeniedDriver)
        with pytest.raises(HostError, match=VALUE_READ) as denied:
            await host.read_value("n", "v")
        assert denied.value.code == "forbidden"
        assert await host.resolve(_ROOT / "book.py") == "n"


@pytest.mark.asyncio
async def test_notebook_files_lists_each_catalog_notebook_file() -> None:
    async with HostClient(
        _URL, "host", transport=httpx.MockTransport(lambda _: catalog([], []))
    ) as host:
        assert await host.notebook_files() == (_ROOT / "book.py",)


@pytest.mark.asyncio
async def test_require_reports_absent_and_forbidden_operations() -> None:
    async with HostClient(
        _URL,
        "host",
        transport=httpx.MockTransport(
            lambda _: catalog(["runtime.execute", "notebook.emit"], ["runtime.execute"])
        ),
    ) as host:
        await host.require("n", {"runtime.execute"})
        with pytest.raises(HostError) as refusal:
            await host.require("n", {"runtime.stop", "notebook.emit"})
        assert refusal.value.code == "forbidden"
        assert "Missing operations: runtime.stop." in str(refusal.value)
        assert "Forbidden operations: notebook.emit." in str(refusal.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "named"), [("marimo", True), ("Example Host", False), (None, False)]
)
async def test_refusals_name_the_tested_marimo_release_on_marimo_hosts(
    name: str | None, named: bool
) -> None:
    transport = httpx.MockTransport(lambda _: catalog(["runtime.run"], ["runtime.run"]))
    async with HostClient(_URL, "host", transport=transport, name=name) as host:
        with pytest.raises(HostError) as refusal:
            await host.require("n", {"runtime.execute"})
    assert ("Tested with marimo 0.26.0." in str(refusal.value)) is named


@pytest.mark.asyncio
async def test_require_reports_an_unsupported_protocol_for_a_missing_host_record() -> None:
    async with HostClient(
        _URL,
        "host",
        transport=httpx.MockTransport(lambda _: stream(event("ready", {}, "r"))),
    ) as host:
        with pytest.raises(HostError, match="v1 catalog") as refusal:
            await host.require("n", {"runtime.start"})
        assert refusal.value.code == "unsupported-protocol"


@pytest.mark.asyncio
async def test_emit_and_resume_preserve_request_key_and_opaque_cursor() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer host"
        if request.url.path.endswith("/emit"):
            assert request.headers["idempotency-key"] == "one"
            assert json.loads(request.content) == {"type": "example.message", "data": [1, 2]}
            return httpx.Response(204)
        if request.headers.get("last-event-id") == "a-19":
            assert request.url.params["kinds"] == "custom"
            return stream(
                event(
                    "custom",
                    {"custom": {"type": "example.message", "data": [1, 2]}, "request_id": "one"},
                    "next-a",
                )
            )
        return catalog(["notebook.emit"], ["notebook.emit"])

    async with HostClient(_URL, "host", transport=httpx.MockTransport(respond)) as host:
        snap = await host.snapshot()
        await host.emit("n", "example.message", [1, 2], key="one")
        async with host.events("n", kinds=("custom",), cursor=snap[-1].id) as events:
            received = await anext(events)
        assert (received.kind, received.id, received.data["custom"]["data"]) == (
            "custom",
            "next-a",
            [1, 2],
        )


@pytest.mark.asyncio
async def test_editor_routes_use_the_separate_site_credential_and_reject_redirects() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert (
            request.url.path == "/project/inspect"
            and request.headers["authorization"] == "Bearer editor"
        )
        return httpx.Response(302, headers={"Location": "http://different.test/"})

    async with HostClient(
        _URL, "host", access_token="editor", transport=httpx.MockTransport(respond)
    ) as host:
        with pytest.raises(HostError) as refusal:
            await host.request("GET", "inspect", editor=True)
        assert refusal.value.status == 302
        with pytest.raises(ValueError):
            await host.request("GET", "https://different.test/secret")
        with pytest.raises(ValueError):
            await host.request("GET", "inspect", headers={"Authorization": "other"})


@pytest.mark.asyncio
async def test_disrupted_run_cancels_only_its_accepted_run() -> None:
    sent: list[str] = []

    class DropStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield event("ready", {}, "cursor")
            assert sent == ["POST"]
            yield event("reset", {})

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("kinds") == "document,cell":
            return stream(
                event("cell", {"cell": {"id": "c", "etag": "v2"}}),
                event("document", {"document": {"order": ["c"]}}),
                event("ready", {}, "cursor"),
            )
        if request.method == "GET":
            return httpx.Response(
                200, headers={"Content-Type": "text/event-stream"}, stream=DropStream()
            )
        sent.append(request.method)
        if request.method == "POST":
            assert json.loads(request.content) == {"cells": [{"id": "c", "etag": "v2"}]}
        if request.method == "DELETE":
            assert request.url.path.endswith("/runtime/runs/owned")
        return httpx.Response(202, json={"id": "owned"})

    async with HostClient(_URL, "host", transport=httpx.MockTransport(respond)) as host:
        with pytest.raises(HostError, match="reset"):
            await host.run_cells("n")
    assert sent == ["POST", "DELETE"]


class _RunHost:
    """Accept one run, hold its 202 until released, and track its state."""

    def __init__(self) -> None:
        self.run: str | None = None
        self.accepted = anyio.Event()
        self.reply = anyio.Event()

    async def respond(self, request: httpx.Request) -> httpx.Response:
        if request.url.params.get("kinds") == "document,cell":
            return stream(
                event("cell", {"cell": {"id": "c", "etag": "v1"}}),
                event("document", {"document": {"order": ["c"]}}),
                event("ready", {}, "cursor"),
            )

        class Follow(httpx.AsyncByteStream):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                yield event("ready", {}, "cursor")
                await anyio.sleep_forever()

        if request.method == "GET":
            return httpx.Response(
                200, headers={"Content-Type": "text/event-stream"}, stream=Follow()
            )
        if request.method == "POST":
            self.run = "running"
            self.accepted.set()
            await self.reply.wait()
            return httpx.Response(202, json={"id": "r1", "runtime_id": "rt"})
        assert request.method == "DELETE" and request.url.path.endswith("/runtime/runs/r1")
        if self.run != "running":
            return httpx.Response(409, json={})
        self.run = "cancelled"
        return httpx.Response(202, json={"id": "r1"})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "interruption",
    [
        "caller cancels while submitting",
        "client closes while submitting",
        "client closes while following",
    ],
)
async def test_interrupted_run_is_cancelled_on_the_host(interruption: str) -> None:
    host_side = _RunHost()
    host = HostClient(_URL, "host", transport=httpx.MockTransport(host_side.respond))

    async def run_cells() -> None:
        with pytest.raises(HostError):
            await host.run_cells("n")

    with anyio.fail_after(5):
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(run_cells)
            await host_side.accepted.wait()
            if interruption == "caller cancels while submitting":
                tasks.cancel_scope.cancel()
                host_side.reply.set()
            elif interruption == "client closes while submitting":
                tasks.start_soon(host.aclose)
                await anyio.wait_all_tasks_blocked()
                host_side.reply.set()
            else:
                host_side.reply.set()
                await anyio.wait_all_tasks_blocked()
                await host.aclose()
        await host.aclose()
    assert host_side.run == "cancelled"


@pytest.mark.asyncio
async def test_close_cancels_a_submitted_run_nobody_followed() -> None:
    host_side = _RunHost()
    host_side.reply.set()
    async with HostClient(_URL, "host", transport=httpx.MockTransport(host_side.respond)) as host:
        assert (await host.run("n", [{"id": "c"}]))["id"] == "r1"
    assert host_side.run == "cancelled"


@pytest.mark.asyncio
async def test_close_cancels_only_runs_no_stream_showed_completed() -> None:
    accepted = count()
    cancelled = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"id": f"r{next(accepted)}", "runtime_id": "rt"})
        if request.method == "DELETE":
            cancelled.append(request.url.path.rsplit("/", 1)[1])
            return httpx.Response(202, json={})
        completed = {"status": "completed", "outcome": {"kind": "succeeded"}}
        if request.url.path.endswith("/notebooks/other/events"):
            # Run IDs belong to a notebook. Another notebook's run r2 is unrelated.
            return stream(
                event("run", {"run": {"id": "r2", "state": completed}}),
                event("ready", {}, "cursor"),
            )
        return stream(
            event("run", {"run": {"id": "r0", "state": {"status": "running"}}}),
            event("run", {"run": {"id": "r0", "state": completed}}),
            event("run", {"run": {"id": "r1", "state": completed}}),
            event("run", {"run": {"id": "r2", "state": {"status": "running"}}}),
            event("ready", {}, "cursor"),
        )

    async with HostClient(_URL, "host", transport=httpx.MockTransport(respond)) as host:
        for _ in range(3):
            await host.run("n", [{"id": "c"}])
        for notebook in ("n", "other"):
            async with host.events(notebook, kinds=("run",)) as events:
                async for item in events:
                    if item.kind == "ready":
                        break
    assert cancelled == ["r2"]


@pytest.mark.asyncio
async def test_forward_preserves_the_upstream_failure_and_stream_content() -> None:
    payload = b'{"type":"urn:marimo:problem:precondition-failed","cell":{"id":"c1"}}'
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.headers["Authorization"] == "Bearer host"
        assert request.headers.get("cookie") is None
        assert request.content == b"opaque data"
        assert request.url.params.get_list("op") == ["a", "b"]
        return httpx.Response(
            412,
            headers={
                "ETag": "edited",
                "Content-Type": "application/problem+json",
                "Set-Cookie": "private=x; Path=/",
            },
            content=payload,
        )

    async with HostClient(_URL, "host", transport=httpx.MockTransport(respond)) as host:
        for _ in range(2):
            async with host.forward(
                "POST",
                "notebooks/n/edits",
                params=[("op", "a"), ("op", "b")],
                body=b"opaque data",
                headers={"If-Match": "stale", "Content-Type": "application/octet-stream"},
            ) as reply:
                assert reply.status_code == 412
                assert reply.headers["ETag"] == "edited"
                assert b"".join([part async for part in reply.aiter_bytes()]) == payload
    assert calls == 2


@pytest.mark.asyncio
async def test_a_host_problem_keeps_its_extension_members() -> None:
    problem = {
        "type": "urn:marimo:problem:not-acceptable",
        "title": "Not acceptable",
        "status": 406,
        "detail": "summary answers in application/json.",
        "available": ["application/json"],
    }

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            406, json=problem, headers={"Content-Type": "application/problem+json"}
        )

    async with HostClient(_URL, "host", transport=httpx.MockTransport(respond)) as host:
        with pytest.raises(HostError) as raised:
            await host.request("GET", "notebooks/n/studio/values/summary")

    assert (raised.value.code, raised.value.status) == ("not-acceptable", 406)
    assert raised.value.problem == problem


@pytest.mark.asyncio
async def test_file_backed_marimo_inputs_bind_before_runtime_start() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return stream(
            event("host", {"host": {"operations": ["runtime.start"]}}),
            event(
                "notebook",
                {"notebook": {"id": "n", "path": "report.py", "operations": ["runtime.start"]}},
            ),
            event("ready", {}, "c"),
        )

    transport = httpx.MockTransport(respond)
    async with HostClient(
        _URL, "host", access_token="editor", transport=transport, name="marimo"
    ) as host:
        assert isinstance((await resolve_drivers(host, "n")).inputs, MarimoWidgetDriver)
    async with HostClient(_URL, "host", transport=transport, name="marimo") as host:
        inputs = (await resolve_drivers(host, "n")).inputs
    assert isinstance(inputs, UnsupportedDriver)
    with pytest.raises(HostError, match="without editor access"):
        require_driver(inputs, "set input controls")


@pytest.mark.asyncio
async def test_notebook_subscriptions_identify_internal_and_forwarded_attachments() -> None:
    identities: list[str | None] = []

    def respond(request: httpx.Request) -> httpx.Response:
        identities.append(request.headers.get("Marimo-Attachment-Identity"))
        return stream(event("ready", {}, "last"))

    async with HostClient(
        _URL, "host", key_factory=lambda: "private/abc", transport=httpx.MockTransport(respond)
    ) as host:
        await host.snapshot()
        await host.snapshot("n")
        async with host.events("n", headers={"marimo-attachment-identity": "reader"}) as frames:
            assert (await anext(frames)).kind == "ready"
    assert identities == [None, "private/abc", "reader"]


@pytest.mark.asyncio
async def test_close_interrupts_open_streams_and_joins_overlapping_cleanup() -> None:
    reading, closing, release = anyio.Event(), anyio.Event(), anyio.Event()
    closed = []

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield event("ready", {}, "last")
            reading.set()
            await anyio.sleep_forever()

        async def aclose(self) -> None:
            closing.set()
            await release.wait()

    host = HostClient(
        _URL,
        "host",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, headers={"Content-Type": "text/event-stream"}, stream=Body()
            )
        ),
    )

    async def reader() -> None:
        async with host.events("n") as stream:
            assert (await anext(stream)).kind == "ready"
            with pytest.raises(HostError) as failure:
                await anext(stream)
            assert failure.value.code == "closed"

    async def close_client(name: str) -> None:
        await host.aclose()
        closed.append(name)

    with anyio.fail_after(3):
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(reader)
            await reading.wait()
            tasks.start_soon(close_client, "first")
            await closing.wait()
            tasks.start_soon(close_client, "second")
            await anyio.sleep(0)
            assert closed == []
            release.set()
    assert sorted(closed) == ["first", "second"]


@pytest.mark.asyncio
async def test_close_settles_an_inflight_request_before_it_returns_a_response() -> None:
    opening, finished = anyio.Event(), anyio.Event()

    async def respond(request: httpx.Request) -> httpx.Response:
        opening.set()
        try:
            await anyio.sleep_forever()
        finally:
            finished.set()
        raise AssertionError("unreachable")

    host = HostClient(_URL, "host", transport=httpx.MockTransport(respond))

    async def open_stream() -> None:
        with pytest.raises(HostError) as failure:
            async with host.catalog_events():
                pytest.fail("Closed client handed off a new stream")
        assert failure.value.code == "closed"

    with anyio.fail_after(3):
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(open_stream)
            await opening.wait()
            await host.aclose()
            assert finished.is_set()


@pytest.mark.asyncio
async def test_close_discards_a_buffered_event_of_a_snapshot_stream() -> None:
    host = HostClient(_URL, "host", transport=httpx.MockTransport(lambda _: catalog([], [])))
    async with host.catalog_events() as stream:
        assert (await anext(stream)).kind == "host"
        await host.aclose()
        with pytest.raises(HostError) as failure:
            await anext(stream)
        assert failure.value.code == "closed"


@pytest.mark.asyncio
@pytest.mark.parametrize("directory", [False, True], ids=["file", "directory"])
async def test_owned_startup_matches_catalog_project_through_canonical_root(
    tmp_path: Path, directory: bool
) -> None:
    root = (tmp_path / "project").resolve()
    root.mkdir()
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(root, target_is_directory=True)
    except OSError:
        pytest.skip("Creating directory symlinks requires privileges on this host.")
    book = root / "book.py"
    book.touch()
    notebook_id = "notebook/opaque%20id"
    response = (
        event("host", {"host": {"operations": []}}),
        event(
            "project", {"project": {"id": "project:key", "root": str(alias), "status": "indexed"}}
        ),
        event(
            "notebook",
            {
                "notebook": {
                    "id": notebook_id,
                    "project_id": "project:key",
                    "path": "book.py",
                    "operations": [],
                }
            },
        ),
        event("ready", {}, "r"),
    )
    async with HostClient(
        _URL, "host", transport=httpx.MockTransport(lambda _: stream(*response))
    ) as host:
        with anyio.fail_after(1):
            assert await host._opened_files(root if directory else book, directory, ()) == {
                notebook_id: book,
            }
        assert await host.resolve(book) == notebook_id


def test_the_editor_link_carries_the_editor_credential_only_with_editor_access() -> None:
    editor = HostClient("http://127.0.0.1:2718/base/api/marimo/v1", "host", access_token="a b/c")
    bearer = HostClient("http://127.0.0.1:2718/base/api/marimo/v1", "host")

    assert editor.editor_url == "http://127.0.0.1:2718/base/?access_token=a%20b%2Fc"
    assert bearer.editor_url is None
