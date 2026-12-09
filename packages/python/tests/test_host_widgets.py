from __future__ import annotations

import dataclasses
import json
import sys
from collections.abc import Iterable
from itertools import count
from pathlib import Path

import anyio
import httpx
import pytest
from external_adapters import (
    STUDIO_OPERATIONS,
    WIDGET_READ,
    WIDGET_SEND,
    StudioStyleAdapter,
    StudioWidgetChannel,
)
from marimo_export._json import JsonValue
from marimo_export.host import (
    HostClient,
    HostError,
    MarimoLauncher,
    WidgetState,
    discover_hosts,
    open_host,
)
from marimo_export.host.experimental import (
    InputDriver,
    MarimoWidgetChannel,
    require_driver,
    resolve_drivers,
)

# A host reports absolute native paths, which carry a drive on Windows.
_ROOT = Path("/work").resolve()


def _snapshot(records: Iterable[tuple[str, dict]]) -> httpx.Response:
    data = (
        "".join(
            f"event: {kind}\ndata: {json.dumps({kind: record})}\n\n" for kind, record in records
        )
        + "event: ready\ndata: {}\n\n"
    )
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=data)


async def _inputs(host: HostClient, notebook_id: str = "n") -> InputDriver:
    drivers = await resolve_drivers(host, notebook_id, adapters=(StudioStyleAdapter(),))
    return require_driver(drivers.inputs, "drive controls")


def _catalog(operations: tuple[str, ...], grants: tuple[str, ...]) -> httpx.Response:
    return _snapshot(
        (
            ("host", {"operations": operations}),
            ("project", {"id": "project", "root": str(_ROOT)}),
            (
                "notebook",
                {"id": "n", "project_id": "project", "path": "report.py", "operations": grants},
            ),
            (
                "runtime",
                {
                    "id": "r",
                    "notebook_id": "n",
                    "marimo_version": "0.26.0",
                    "state": {"status": "ready"},
                },
            ),
        )
    )


@pytest.mark.asyncio
async def test_host_widget_capability_forwards_granted_reads_and_honors_write_denials() -> None:
    models: list[JsonValue] = [
        {"op": "model-lifecycle", "model_id": "m", "message": {"method": "open"}}
    ]

    def reply(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer host"
        if request.url.path.endswith("/events"):
            return _catalog((WIDGET_READ, WIDGET_SEND), (WIDGET_READ,))
        assert request.url.path == "/api/marimo/v1/notebooks/n/runtime/studio/widgets"
        return httpx.Response(
            200, json={"runtime_id": "r", "values": {"control": 5}, "models": models}
        )

    async with HostClient(
        "http://localhost/api/marimo/v1",
        "host",
        access_token="editor",
        transport=httpx.MockTransport(reply),
    ) as host:
        channel = StudioWidgetChannel(host, send=False)
        assert await channel.read("n") == WidgetState("r", {"control": 5}, tuple(models))
        with pytest.raises(HostError) as denied:
            await channel.send("n", {"kind": "set_values", "values": {"control": 2}}, key="update")
        assert denied.value.status == 403


@pytest.mark.asyncio
async def test_editor_send_deduplicates_concurrent_retries_and_rejects_key_conflicts() -> None:
    submissions = []
    entered = anyio.Event()
    release = anyio.Event()
    runtime = {
        "id": "r",
        "notebook_id": "n",
        "marimo_version": "0.26.0",
        "state": {"status": "ready"},
    }

    async def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/marimo/v1/"):
            assert request.headers["authorization"] == "Bearer host"
            return _catalog(("runtime.run",), ("runtime.run",))
        assert request.headers["authorization"] == "Bearer editor"
        if request.url.path == "/sse":
            assert request.url.params["file"].endswith("report.py")
            assert request.url.params["kiosk"] == "true"
            return _snapshot(
                (("runtime", runtime), ("marimo", {"op": "kernel-ready", "ui_values": {}}))
            )
        assert request.url.path == "/api/kernel/set_ui_element_value"
        assert request.headers["Marimo-Session-Id"]
        submissions.append(json.loads(request.content))
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"success": True})

    async with HostClient(
        "http://localhost/api/marimo/v1",
        "host",
        access_token="editor",
        transport=httpx.MockTransport(reply),
    ) as host:
        channel = MarimoWidgetChannel(host)

        async def change() -> None:
            assert (
                await channel.send(
                    "n", {"kind": "set_values", "values": {"control": 5}}, key="retry"
                )
                == runtime
            )

        async with anyio.create_task_group() as group:
            group.start_soon(change)
            await entered.wait()
            group.start_soon(change)
            with pytest.raises(HostError) as refused:
                await channel.send(
                    "n", {"kind": "set_values", "values": {"control": 6}}, key="retry"
                )
            assert refused.value.code == "conflict"
            release.set()
        await change()
        assert submissions == [{"objectIds": ["control"], "values": [5]}]


@pytest.mark.asyncio
@pytest.mark.parametrize("race", ["none", "revision", "replacement"])
async def test_scoped_host_confirms_controls_through_revision_bound_value_reads(
    race: str,
) -> None:
    offered = STUDIO_OPERATIONS
    value, update = 1, 0
    runtime = {
        "id": "r",
        "notebook_id": "n",
        "marimo_version": "0.26.0",
        "state": {"status": "ready"},
    }
    html = (
        '<marimo-ui-element object-id="A">'
        '<marimo-slider data-initial-value="1" data-start="0" data-stop="9" data-step="1">'
        "</marimo-slider></marimo-ui-element>"
    )

    def reply(request: httpx.Request) -> httpx.Response:
        nonlocal value, update
        variable_id = "new" if value == 4 and race == "replacement" else "v"
        route = request.url.path.split("/api/marimo/v1/")[1]
        revision = {"execution_id": "e", "update": update}
        if route == "events":
            return _catalog(offered, offered)
        if route == "notebooks/n/events":
            if race == "revision" and value == 4 and "runtime" in request.url.params["kinds"]:
                revision = {"execution_id": "e", "update": update + 1}
            return _snapshot(
                (
                    ("runtime", runtime),
                    (
                        "variable",
                        {
                            "name": "amount",
                            "type": "slider",
                            "id": variable_id,
                            "revision": revision,
                        },
                    ),
                )
            )
        if route.endswith(f"/variables/{variable_id}/value"):
            return httpx.Response(
                200,
                json={
                    "variable_id": variable_id,
                    "revision": revision,
                    "value": {"kind": "media", "media": {"mimetype": "text/html", "data": html}},
                },
            )
        if route.endswith("/widgets/send"):
            assert json.loads(request.content) == {"kind": "set_values", "values": {"A": 4}}
            value, update = 4, update + 1
            return httpx.Response(202, json=runtime)
        assert route.endswith("/widgets")
        return httpx.Response(200, json={"runtime_id": "r", "values": {"A": value}, "models": []})

    async with HostClient(
        "http://localhost/api/marimo/v1", "host", transport=httpx.MockTransport(reply)
    ) as host:
        inputs = await _inputs(host)
        if race != "none":
            with pytest.raises(HostError) as refused:
                await inputs.set_values("n", {"amount": 4}, key="write")
            assert refused.value.code == "conflict"
        else:
            snapshot = await inputs.set_values("n", {"amount": 4}, key="write")
            assert snapshot.values == {"amount": 4}
            assert snapshot.widgets is not None and snapshot.widgets.values == {"A": 4}


@pytest.mark.asyncio
@pytest.mark.parametrize(("observed", "written"), [(1, True), (2, False)])
async def test_compare_and_set_writes_only_from_the_expected_control_value(
    observed: int, written: bool
) -> None:
    offered = STUDIO_OPERATIONS
    value, update = 1, 0
    runtime = {
        "id": "r",
        "notebook_id": "n",
        "marimo_version": "0.26.0",
        "state": {"status": "ready"},
    }
    html = (
        '<marimo-ui-element object-id="A">'
        '<marimo-slider data-initial-value="1" data-start="0" data-stop="9" data-step="1">'
        "</marimo-slider></marimo-ui-element>"
    )

    def reply(request: httpx.Request) -> httpx.Response:
        nonlocal value, update
        route = request.url.path.split("/api/marimo/v1/")[1]
        revision = {"execution_id": "e", "update": update}
        if route == "events":
            return _catalog(offered, offered)
        if route == "notebooks/n/events":
            variable = {"name": "amount", "type": "slider", "id": "v", "revision": revision}
            return _snapshot((("runtime", runtime), ("variable", variable)))
        if route.endswith("/variables/v/value"):
            media = {"mimetype": "text/html", "data": html}
            return httpx.Response(
                200,
                json={
                    "variable_id": "v",
                    "revision": revision,
                    "value": {"kind": "media", "media": media},
                },
            )
        if route.endswith("/widgets/send"):
            value, update = 4, update + 1
            return httpx.Response(202, json=runtime)
        return httpx.Response(200, json={"runtime_id": "r", "values": {"A": value}, "models": []})

    submissions = []
    async with HostClient(
        "http://localhost/api/marimo/v1", "host", transport=httpx.MockTransport(reply)
    ) as host:
        inputs = await _inputs(host)
        current = await inputs.read_state("n", names=("amount",))
        control = current.controls["amount"]
        assert current.runtime_id == "r"
        write = inputs.set_values(
            "n",
            {"amount": 4},
            key="write",
            expected=dataclasses.replace(current, values={"amount": observed}),
            submitted=lambda: submissions.append("amount"),
        )
        if written:
            state = await write
            assert state.values == {"amount": 4}
            assert state.controls["amount"].revision != control.revision
            assert submissions == ["amount"]
        else:
            with pytest.raises(HostError) as refused:
                await write
            assert refused.value.code == "conflict"
            assert (value, submissions) == (1, [])


@pytest.mark.asyncio
async def test_discovery_skips_controls_the_host_keeps_from_the_client() -> None:
    offered = STUDIO_OPERATIONS
    runtime = {
        "id": "r",
        "notebook_id": "n",
        "marimo_version": "0.26.0",
        "state": {"status": "ready"},
    }
    revision = {"execution_id": "e", "update": 0}
    html = (
        '<marimo-ui-element object-id="A">'
        '<marimo-slider data-initial-value="1" data-start="0" data-stop="9" data-step="1">'
        "</marimo-slider></marimo-ui-element>"
    )

    def reply(request: httpx.Request) -> httpx.Response:
        route = request.url.path.split("/api/marimo/v1/")[1]
        if route == "events":
            return _catalog(offered, offered)
        if route == "notebooks/n/events":
            shown = {"name": "shown", "type": "slider", "id": "v1", "revision": revision}
            hidden = {"name": "hidden", "type": "slider", "id": "v2", "revision": revision}
            return _snapshot((("runtime", runtime), ("variable", shown), ("variable", hidden)))
        if route.endswith("/variables/v2/value"):
            problem = {
                "type": "https://marimo.io/problems/forbidden",
                "title": "Forbidden",
                "status": 403,
                "detail": "This view does not declare the value hidden",
            }
            return httpx.Response(
                403, json=problem, headers={"content-type": "application/problem+json"}
            )
        if route.endswith("/widgets"):
            return httpx.Response(200, json={"runtime_id": "r", "values": {}, "models": []})
        media = {"mimetype": "text/html", "data": html}
        return httpx.Response(
            200,
            json={
                "variable_id": "v1",
                "revision": revision,
                "value": {"kind": "media", "media": media},
            },
        )

    async with HostClient(
        "http://localhost/api/marimo/v1", "host", transport=httpx.MockTransport(reply)
    ) as host:
        inputs = await _inputs(host)
        assert list((await inputs.read_state("n")).controls) == ["shown"]
        with pytest.raises(HostError) as refused:
            await inputs.read_state("n", names=("hidden",))
        assert refused.value.code == "forbidden"


@pytest.mark.asyncio
async def test_editor_refusal_before_submission_releases_the_write_key() -> None:
    runtime = {
        "id": "r",
        "notebook_id": "n",
        "marimo_version": "0.26.0",
        "state": {"status": "ready"},
    }
    available = False
    writes = []

    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/marimo/v1/"):
            return _catalog(("runtime.run",), ("runtime.run",))
        if request.url.path == "/sse":
            records = (("runtime", runtime), ("marimo", {"op": "kernel-ready"}))
            return _snapshot(records if available else (("close", {}),))
        writes.append(json.loads(request.content))
        return httpx.Response(200, json={"success": True})

    async with HostClient(
        "http://localhost/api/marimo/v1",
        "host",
        access_token="editor",
        transport=httpx.MockTransport(reply),
    ) as host:
        channel = MarimoWidgetChannel(host)
        with pytest.raises(HostError) as refused:
            await channel.send("n", {"kind": "set_values", "values": {"x": 1}}, key="change")
        assert refused.value.code == "no-runtime"
        available = True
        accepted = await channel.send("n", {"kind": "set_values", "values": {"x": 2}}, key="change")
        assert accepted == runtime
    assert writes == [{"objectIds": ["x"], "values": [2]}]


@pytest.mark.asyncio
async def test_editor_write_with_lost_response_is_submitted_once() -> None:
    writes = 0

    def reply(request: httpx.Request) -> httpx.Response:
        nonlocal writes
        if request.url.path.startswith("/api/marimo/v1/"):
            return _catalog(("runtime.run",), ("runtime.run",))
        if request.url.path == "/sse":
            return _snapshot(
                (
                    ("runtime", {"id": "r", "state": {"status": "ready"}}),
                    ("marimo", {"op": "kernel-ready"}),
                )
            )
        writes += 1
        raise httpx.ReadError("The response was lost.", request=request)

    async with HostClient(
        "http://localhost/api/marimo/v1",
        "host",
        access_token="editor",
        transport=httpx.MockTransport(reply),
    ) as host:
        channel = MarimoWidgetChannel(host)
        for _ in range(2):
            with pytest.raises(HostError) as failed:
                await channel.send("n", {"kind": "set_values", "values": {"x": 1}}, key="change")
            assert failed.value.code == "connection-failed"
    assert writes == 1


@pytest.mark.application
@pytest.mark.asyncio
async def test_widget_emulation_attachments_use_the_client_key_factory(tmp_path: Path) -> None:
    source = tmp_path / "slider.py"
    source.write_text(
        """import marimo
app = marimo.App()

@app.cell
def _():
    import marimo as mo
    slider = mo.ui.slider(1, 9, value=1)
    slider
    return (slider,)

@app.cell
def _(slider):
    total = slider.value * 2
    total
    return (total,)
""",
        encoding="utf-8",
    )
    keys = count()
    async with open_host(
        source,
        launcher=MarimoLauncher((sys.executable, "-m", "marimo")),
        key_factory=lambda: f"widget-client-{next(keys)}",
    ) as (host, (notebook,)):
        await host.start(notebook)
        await host.run_cells(notebook)
        drivers = await resolve_drivers(host, notebook)
        inputs = require_driver(drivers.inputs, "drive controls")
        slider = (await inputs.read_state(notebook, names=("slider",))).controls["slider"]
        record = next(item for item in discover_hosts() if item.url == host.api_url)
        async with (
            HostClient.from_record(record) as observer,
            observer.events(notebook, kinds=("attachment", "run")) as events,
        ):
            async for event in events:
                if event.kind == "ready":
                    break
            await MarimoWidgetChannel(host).send(
                notebook, {"kind": "set_values", "values": {slider.object_id: 2}}, key="set"
            )
            identities = []
            with anyio.fail_after(5):
                async for event in events:
                    if event.kind == "attachment":
                        identities.append(event.data["attachment"]["identity"])
                    if event.kind == "run":
                        run = event.data["run"]
                        if (
                            run["origin"]["kind"] == "runtime"
                            and run["state"]["status"] == "completed"
                        ):
                            break
            assert identities and all(ident.startswith("widget-client-") for ident in identities)
