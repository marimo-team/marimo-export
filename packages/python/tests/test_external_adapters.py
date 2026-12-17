"""External host adapters plug into marimo-export through its public SPI alone.

This module defines an example host extension that the installed package
knows nothing about. Its three operations sit beside Host Protocol v1:

| Operation            | Route                                            | Driver                 |
| -------------------- | ------------------------------------------------ | ---------------------- |
| `example.binding`    | `GET/POST notebooks/{id}/example/bindings`       | `InputDriver`          |
| `example.syntax`     | `example.syntax` records in the notebook stream  | `SourceOverrideDriver` |
| `example.value.read` | `GET notebooks/{id}/example/values/{variable}`   | `ValueReader`          |

A binding write carries the revision of each control it expects, and the host
refuses a stale one with HTTP 412, so the driver is an atomic compare-and-set.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import tempfile
import textwrap
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

import anyio
import httpx
import psutil
import pytest
from external_adapters import VALUE_READ, StudioStyleAdapter
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule
from marimo_export import ReadSpec, RecordingError, StateSpace, open_recording
from marimo_export import read as read_value
from marimo_export.host import (
    HostClient,
    HostError,
    HostEvent,
    MediaHandle,
    Revision,
    SubprocessLauncher,
    ValueMedia,
    ValueRead,
    open_host,
)
from marimo_export.host.experimental import (
    AdapterContext,
    Control,
    DeniedDriver,
    HostAdapter,
    HostDrivers,
    InputSnapshot,
    MarimoAdapter,
    OverridePlan,
    PythonScratchValueReader,
    ReadFeature,
    UnsupportedDriver,
    check_reads,
    register_adapter,
    registered_adapters,
    require_driver,
    resolve_drivers,
    unregister_adapter,
)
from marimo_export.operation import ExportOperation
from marimo_export.recorder import discover_states, record
from marimo_export.values import Rules, Size, Transform
from marimo_export.wire import JsonValue

BINDING = "example.binding"
SYNTAX = "example.syntax"
VALUE = "example.value.read"
EXAMPLE_OPERATIONS = (BINDING, SYNTAX, VALUE)
_URL = "http://127.0.0.1:2718/api/marimo/v1"


def _plain(value: object) -> Any:
    """Return recorded frozen JSON as plain values for nested assertions."""
    return json.loads(json.dumps(value, default=dict))


def _segment(value: str) -> str:
    return quote(value, safe="")


def _problem(code: str, status: int, detail: str) -> dict[str, JsonValue]:
    return {
        "type": f"urn:example:problem:{code}",
        "title": code.replace("-", " ").capitalize(),
        "status": status,
        "detail": detail,
    }


# ---------------------------------------------------------------------------
# The example adapter, built only on the public marimo_export SPI.
# ---------------------------------------------------------------------------


def _control(row: dict[str, Any]) -> Control:
    revision = row["revision"]
    return Control(
        name=row["name"],
        object_id=f"example-{row['variable_id']}",
        plugin=row["widget"],
        initial=row["initial"],
        domain=row["domain"],
        variable_id=row["variable_id"],
        revision=Revision(revision["execution_id"], revision["update"]),
    )


class ExampleInputDriver:
    """Read and set example bindings with the host's revision compare-and-set."""

    atomic_cas = True

    def __init__(self, client: HostClient) -> None:
        self.client = client

    def _snapshot(self, data: dict[str, Any], names: Collection[str] | None) -> InputSnapshot:
        rows = [
            row
            for row in data["bindings"]
            if (row["domain"] is not None if names is None else row["name"] in names)
        ]
        controls = {row["name"]: _control(row) for row in rows}
        values = {row["name"]: row["value"] for row in rows}
        return InputSnapshot(
            controls=controls,
            values=values,
            widgets=None,
            runtime_id=data["runtime_id"],
            revisions={row["name"]: row["commits"] for row in rows},
            held=values,
        )

    async def read_state(
        self,
        notebook_id: str,
        *,
        names: Collection[str] | None = None,
        snapshot: tuple[HostEvent, ...] | None = None,
    ) -> InputSnapshot:
        data = await self.client.request(
            "GET", f"notebooks/{_segment(notebook_id)}/example/bindings"
        )
        return self._snapshot(data, names)

    async def set_values(
        self,
        notebook_id: str,
        values: Mapping[str, JsonValue],
        *,
        expected: InputSnapshot | None = None,
        key: str | None = None,
        submitted: Callable[[], None] | None = None,
    ) -> InputSnapshot:
        body: dict[str, Any] = {"values": dict(values)}
        if expected is not None:
            if not set(values) <= set(expected.controls):
                raise ValueError("expected must bind each control in values.")
            body["runtime_id"] = expected.runtime_id
            body["expected"] = {name: expected.revisions[name] for name in values}
        try:
            data = await self.client.request(
                "POST",
                f"notebooks/{_segment(notebook_id)}/example/bindings",
                body=body,
                key=key or self.client.new_key(),
            )
        except HostError as error:
            if error.status == 412:
                raise HostError(
                    "conflict", "A binding changed before the write.", status=412
                ) from error
            if error.status == 422:
                raise HostError(
                    "invalid-control", "A binding rejects this value.", status=422
                ) from error
            if submitted is not None and (error.status is None or error.status >= 500):
                # The write may have reached the runtime.
                submitted()
            raise
        if submitted is not None:
            submitted()
        return self._snapshot(data, tuple(values))


def _utf16_slice(text: str, start: int, end: int) -> tuple[str, str, str]:
    encoded = text.encode("utf-16-le")
    return (
        encoded[: 2 * start].decode("utf-16-le"),
        encoded[2 * start : 2 * end].decode("utf-16-le"),
        encoded[2 * end :].decode("utf-16-le"),
    )


def literal(language: str, value: JsonValue) -> str:
    """Spell a scalar JSON value as a literal of the cell's language."""
    if isinstance(value, (list, dict)):
        raise HostError("invalid-request", "The example host overrides only scalar literals.")
    if language == "python":
        return repr(value)
    if language == "javascript":
        return json.dumps(value, ensure_ascii=False)
    if language == "sql":
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, str):
            return "'" + value.replace("'", "''") + "'"
        return repr(value)
    if language == "lua":
        if value is None:
            return "nil"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, str):
            escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            return f'"{escaped}"'
        return repr(value)
    raise HostError("unsupported-operation", f"The example host cannot override {language} cells.")


class ExampleSyntaxDriver:
    """Replace the UTF-16 source ranges the host reports for each input's literal."""

    snapshot_kinds: tuple[str, ...] = (SYNTAX,)

    def plan(self, snapshot: tuple[HostEvent, ...], names: Collection[str]) -> OverridePlan:
        ranges: dict[str, JsonValue] = {}
        cells: dict[str, list[str]] = {}
        for event in snapshot:
            if event.kind != SYNTAX:
                continue
            row = event.data[SYNTAX]
            if row["name"] in names:
                ranges[row["name"]] = {
                    "cell_id": row["cell_id"],
                    "language": row["language"],
                    "start": row["range"][0],
                    "end": row["range"][1],
                }
                cells.setdefault(row["cell_id"], []).append(row["name"])
        missing = sorted(set(names) - ranges.keys())
        if missing:
            raise HostError("not-found", f"No literal defines {missing[0]!r}.")
        return OverridePlan(
            cells={cell: tuple(sorted(found)) for cell, found in cells.items()},
            data={"ranges": ranges},
        )

    def rewrite(
        self, cell_code: str, cell_id: str, plan: OverridePlan, values: Mapping[str, JsonValue]
    ) -> str:
        ranges = plan.data["ranges"]
        assert isinstance(ranges, dict)
        spans = []
        for name in plan.cells[cell_id]:
            span = ranges[name]
            assert isinstance(span, dict)
            spans.append((span["start"], span["end"], span["language"], name))
        # Replace from the end so earlier offsets stay valid.
        for start, end, language, name in sorted(spans, reverse=True):
            assert isinstance(start, int) and isinstance(end, int) and isinstance(language, str)
            before, _, after = _utf16_slice(cell_code, start, end)
            cell_code = before + literal(language, values[name]) + after
        return cell_code


def _pointer(document: JsonValue, pointer: str) -> JsonValue:
    if not pointer:
        return document
    if not pointer.startswith("/"):
        raise HostError("invalid-request", "A pointer starts with '/'.")
    for raw in pointer[1:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(document, dict) and token in document:
            document = document[token]
        elif isinstance(document, list) and token.isdigit() and int(token) < len(document):
            document = document[int(token)]
        else:
            raise HostError(
                "not-found",
                "The pointer selects no value.",
                status=404,
                problem=_problem("not-found", 404, "The pointer selects no value."),
            )
    return document


class ExampleValueReader:
    """Negotiate a value's media type, verify its digest, and select its pointer locally."""

    features: tuple[ReadFeature, ...] = ("pointer",)

    def __init__(self, client: HostClient) -> None:
        self.client = client

    def check(self, reads: Mapping[str, ReadSpec], rules: Sequence[Rules]) -> None:
        check_reads(reads, rules, features=self.features)

    async def read(
        self,
        notebook_id: str,
        variable_id: str,
        *,
        variable_name: str | None = None,
        revision: Revision | None = None,
        pointer: str = "",
        transform: Transform | None = None,
        accept: Iterable[str] = (),
        size: Size | None = None,
        rules: Sequence[Rules] = (),
        max_bytes: int = 64 * 1024 * 1024,
    ) -> ValueRead:
        if size is not None:
            raise HostError("invalid-request", "Example host values have no rendered size.")
        accepted = tuple(accept)
        headers = {"Accept": ", ".join(accepted) if accepted else "*/*"}
        if revision is not None:
            headers["If-Match"] = f'"{revision.execution_id}:{revision.update}"'
        path = f"notebooks/{_segment(notebook_id)}/example/values/{_segment(variable_id)}"
        try:
            async with self.client.response("GET", path, headers=headers) as reply:
                body = await reply.aread()
                content_type = reply.headers["content-type"]
                digest = reply.headers["example-digest"]
                stamp = reply.headers["example-revision"]
        except HostError as error:
            if error.status == 412:
                raise HostError(
                    "conflict",
                    "The variable changed since the expected revision.",
                    status=409,
                    problem=_problem("conflict", 409, "The variable changed."),
                ) from error
            raise
        if len(body) > max_bytes:
            raise HostError("too-large", "The value exceeds the read limit.")
        expected = "sha-256=:" + base64.b64encode(hashlib.sha256(body).digest()).decode() + ":"
        if digest != expected:
            raise HostError("invalid-response", "The value does not match its example-digest.")
        execution, _, update = stamp.rpartition(":")
        mimetype = content_type.partition(";")[0].strip()
        if pointer:
            if mimetype != "application/json":
                raise HostError(
                    "not-acceptable",
                    "A pointer selects within JSON only.",
                    status=406,
                    problem=_problem("not-acceptable", 406, "A pointer needs JSON."),
                )
            selected = _pointer(json.loads(body), pointer)
            body = json.dumps(selected, separators=(",", ":"), ensure_ascii=False).encode()
        textual = mimetype.startswith("text/") or mimetype == "application/json"
        data = body.decode() if textual else base64.b64encode(body).decode()
        answered = mimetype if mimetype in accepted else "*/*"
        return ValueRead(
            variable_id, Revision(execution, int(update)), ValueMedia(mimetype, data), answered
        )

    async def read_media(
        self, notebook_id: str, handle: MediaHandle, *, max_bytes: int = 64 * 1024 * 1024
    ) -> bytes:
        raise HostError("unsupported-operation", "The example host returns every value inline.")


class ExampleAdapter:
    """Bind a driver for each example operation the notebook permits.

    An operation the host offers and the notebook does not permit binds a
    denied driver, so marimo's native mechanisms cannot serve its slot.
    """

    name = "example"

    def __init__(self, priority: int = 20) -> None:
        self.priority = priority

    def bind(self, context: AdapterContext) -> HostDrivers:
        offered, permitted = context.capabilities.offered, context.capabilities.permitted

        def claim(operation: str, make: Callable[[], Any], denied: Callable[[str], Any]) -> Any:
            if operation in permitted:
                return make()
            return denied(operation) if operation in offered else None

        return HostDrivers(
            inputs=claim(BINDING, lambda: ExampleInputDriver(context.client), DeniedDriver),
            overrides=claim(SYNTAX, ExampleSyntaxDriver, DeniedDriver),
            values=claim(VALUE, lambda: ExampleValueReader(context.client), DeniedDriver),
        )


# ---------------------------------------------------------------------------
# A synthetic Host Protocol v1 notebook host that serves the example operations.
# ---------------------------------------------------------------------------


_SLIDER = {"kind": "range", "start": 1, "stop": 3, "step": 1}
_GRID: JsonValue = [[1, 2], [3, 4]]


class ExampleHost:
    """A notebook `n` with a slider `rate`, a NumberGrid `grid`, and `total`.

    `total = sum(grid) * rate` reruns after each binding write. A write
    increments its variable's revision update and its binding's `commits`,
    a counter that began in earlier sessions, so the two never agree. A
    commit names the `commits` it expects. `armed` holds author edits; each
    lands just before the recorder's next binding write commits, after the
    recorder read the binding it expects. `marimo_version` is the version
    the runtime reports, None for a runtime that is not marimo.
    """

    def __init__(
        self,
        *,
        offered: Collection[str] = EXAMPLE_OPERATIONS,
        permitted: Collection[str] | None = None,
        marimo_version: str | None = None,
    ) -> None:
        self.offered = sorted(offered)
        self.permitted = sorted(self.offered if permitted is None else permitted)
        self.marimo_version = marimo_version
        self.serial = 0
        self.values: dict[str, Any] = {"rate": 2, "grid": _GRID}
        self.updates = {"rate": 0, "grid": 0}
        self.commits = {"rate": 40, "grid": 7}
        self.executions = {"c-rate": self._next(), "c-grid": self._next(), "c-total": ""}
        self._rerun()
        self.armed: list[tuple[str, Any]] = []
        self.fired: list[tuple[str, Any]] = []
        self.requests: list[str] = []
        self.refused: list[str] = []

    def _next(self) -> str:
        self.serial += 1
        return f"x{self.serial}"

    def _rerun(self) -> None:
        self.executions["c-total"] = self._next()

    @property
    def total(self) -> int:
        return sum(map(sum, self.values["grid"])) * self.values["rate"]

    def _revision(self, name: str) -> dict[str, Any]:
        return {"execution_id": self.executions[f"c-{name}"], "update": self.updates[name]}

    def _variable(self, name: str) -> dict[str, Any]:
        cell = f"c-{name}"
        execution = self.executions[cell]
        update = self.updates.get(name, 0)
        return {
            "id": f"{cell}-{name}",
            "name": name,
            "execution_id": execution,
            "revision": {"execution_id": execution, "update": update},
        }

    def write(self, values: Mapping[str, Any]) -> None:
        for name, value in values.items():
            self.values[name] = value
            self.updates[name] += 1
            self.commits[name] += 1
        self._rerun()

    def _binding(self, name: str) -> dict[str, Any]:
        grid = name == "grid"
        return {
            "name": name,
            "variable_id": f"c-{name}-{name}",
            "revision": self._revision(name),
            "commits": self.commits[name],
            "widget": "NumberGrid" if grid else "Slider",
            "domain": None if grid else _SLIDER,
            "initial": _GRID if grid else 2,
            "value": self.values[name],
        }

    def bindings(self) -> dict[str, Any]:
        return {"runtime_id": "r1", "bindings": [self._binding(n) for n in ("rate", "grid")]}

    def _records(self) -> list[tuple[str, dict[str, Any]]]:
        book = {"id": "n", "project_id": "p", "path": "example.py", "operations": self.permitted}
        code = {
            "c-rate": "rate = example.slider(1, 3, value=2)",
            "c-grid": "grid = example.number_grid([[1, 2], [3, 4]])",
            "c-total": "total = sum(map(sum, grid)) * rate",
        }
        records: list[tuple[str, dict[str, Any]]] = [
            ("notebook", book),
            (
                "document",
                {
                    "etag": "d1",
                    "order": list(code),
                    "notebook_id": "n",
                    "order_etag": "o",
                    "app_config_etag": "c",
                },
            ),
            (
                "runtime",
                {
                    "id": "r1",
                    "notebook_id": "n",
                    "marimo_version": self.marimo_version,
                    "state": {"status": "ready"},
                },
            ),
        ]
        for cell, source in code.items():
            records.append(("cell", {"id": cell, "code": source, "code_fingerprint": f"f-{cell}"}))
        for cell, execution in self.executions.items():
            depends = (
                {"grid": self._revision("grid"), "rate": self._revision("rate")}
                if cell == "c-total"
                else {}
            )
            records.append(
                (
                    "execution",
                    {
                        "id": execution,
                        "cell_id": cell,
                        "run_id": None,
                        "code_fingerprint": f"f-{cell}",
                        "created_at": None,
                        "runtime_id": "r1",
                        "state": {
                            "status": "completed",
                            "depends_on": depends,
                            "outcome": {"kind": "succeeded"},
                        },
                    },
                )
            )
        records.extend(("variable", self._variable(name)) for name in ("rate", "grid", "total"))
        records.append(
            (
                "output",
                {
                    "execution_id": self.executions["c-total"],
                    "id": f"o-{self.executions['c-total']}",
                    "media": {"mimetype": "text/plain", "data": str(self.total)},
                },
            )
        )
        records.append(
            (
                SYNTAX,
                {"cell_id": "c-rate", "name": "rate", "language": "python", "range": [26, 27]},
            )
        )
        return records

    def _catalog(self) -> list[tuple[str, dict[str, Any]]]:
        return [
            ("host", {"operations": self.offered}),
            ("project", {"id": "p", "root": None}),
            (
                "notebook",
                {"id": "n", "project_id": "p", "path": "example.py", "operations": self.permitted},
            ),
        ]

    def handle(self, request: httpx.Request) -> httpx.Response:
        route = request.url.path.removeprefix("/api/marimo/v1/")
        self.requests.append(f"{request.method} {route}")
        if route in {"events", "notebooks/n/events"}:
            rows = self._catalog() if route == "events" else self._records()
            kinds = set(filter(None, request.url.params.get("kinds", "").split(",")))
            frames = "".join(
                f"event: {kind}\ndata: {json.dumps({kind: row})}\n\n"
                for kind, row in rows
                if not kinds or kind in kinds
            )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=frames + "event: ready\ndata: {}\n\n",
            )
        if route == "notebooks/n/example/bindings":
            if BINDING not in self.permitted:
                return self._refuse(403, "forbidden")
            if request.method == "GET":
                return httpx.Response(200, json=self.bindings())
            return self._commit(json.loads(request.content))
        if route.startswith("notebooks/n/example/values/"):
            if VALUE not in self.permitted:
                return self._refuse(403, "forbidden")
            return self._value(route.rsplit("/", 1)[1], request.headers)
        return httpx.Response(404, json={})

    def _refuse(self, status: int, kind: str) -> httpx.Response:
        self.refused.append(kind)
        return httpx.Response(
            status,
            headers={"Content-Type": "application/problem+json"},
            json={"type": f"urn:example:problem:{kind}", "title": kind, "status": status},
        )

    def _commit(self, body: dict[str, Any]) -> httpx.Response:
        if self.armed:
            # Another client's edit lands between the recorder's read and its commit.
            name, value = self.armed.pop(0)
            self.write({name: value})
            self.fired.append((name, value))
        expected = body.get("expected")
        if expected is not None and (
            body.get("runtime_id") != "r1"
            or any(self.commits[name] != commits for name, commits in expected.items())
        ):
            return self._refuse(412, "stale-binding")
        values = body["values"]
        grid = values.get("grid")
        if grid is not None and (
            not isinstance(grid, list)
            or not grid
            or any(not isinstance(row, list) or len(row) != len(grid[0]) for row in grid)
        ):
            return self._refuse(422, "not-a-grid")
        self.write(values)
        return httpx.Response(200, json=self.bindings())

    def _value(self, variable_id: str, headers: httpx.Headers) -> httpx.Response:
        name = variable_id.rsplit("-", 1)[1]
        row = self._variable(name)
        if row["id"] != variable_id:
            return self._refuse(404, "not-found")
        revision = row["revision"]
        stamp = f"{revision['execution_id']}:{revision['update']}"
        match = headers.get("if-match")
        if match is not None and match != f'"{stamp}"':
            return self._refuse(412, "stale-variable")
        value = self.total if name == "total" else self.values[name]
        accept = [item.strip() for item in headers.get("accept", "*/*").split(",")]
        if "application/json" in accept or "*/*" in accept:
            mimetype, body = "application/json", json.dumps(value).encode()
        elif "text/plain" in accept:
            mimetype, body = "text/plain", str(value).encode()
        else:
            return self._refuse(406, "not-acceptable")
        digest = "sha-256=:" + base64.b64encode(hashlib.sha256(body).digest()).decode() + ":"
        return httpx.Response(
            200,
            headers={"Content-Type": mimetype, "example-digest": digest, "example-revision": stamp},
            content=body,
        )

    def client(
        self, *, adapters: Iterable[Any] = (ExampleAdapter(),), name: str | None = None
    ) -> HostClient:
        return HostClient(
            _URL,
            "grant",
            transport=httpx.MockTransport(self.handle),
            adapters=tuple(adapters),
            name=name,
        )


@pytest.fixture(autouse=True)
def _isolated_registry() -> Any:
    before = registered_adapters()
    yield
    for adapter in registered_adapters():
        unregister_adapter(adapter.name)
    for adapter in before:
        register_adapter(adapter)


# ---------------------------------------------------------------------------
# Example host drivers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_example_adapter_claims_each_permitted_operation() -> None:
    host = ExampleHost()
    async with host.client() as client:
        drivers = await resolve_drivers(client, "n")
        snapshot = await client.snapshot("n")
    assert isinstance(drivers.inputs, ExampleInputDriver) and drivers.inputs.atomic_cas
    assert isinstance(drivers.overrides, ExampleSyntaxDriver)
    assert isinstance(drivers.values, ExampleValueReader)
    # The example host serves no files, and marimo's adapter binds nothing here.
    assert drivers.resources is None
    # The client passes the host's custom records through as it received them.
    syntax = [event.data for event in snapshot if event.kind == SYNTAX]
    assert syntax == [
        {SYNTAX: {"cell_id": "c-rate", "name": "rate", "language": "python", "range": [26, 27]}}
    ]


@pytest.mark.asyncio
async def test_example_binding_write_refuses_a_stale_expectation() -> None:
    host = ExampleHost()
    async with host.client() as client:
        inputs = (await resolve_drivers(client, "n")).inputs
        assert inputs is not None
        expected = await inputs.read_state("n", names=("rate", "grid"))
        assert expected.widgets is None
        assert expected.values == {"rate": 2, "grid": _GRID}
        host.armed.append(("rate", 3))
        with pytest.raises(HostError) as stale:
            await inputs.set_values("n", {"rate": 1}, expected=expected)
        assert (stale.value.code, stale.value.status) == ("conflict", 412)
        assert host.values["rate"] == 3
        current = await inputs.read_state("n", names=("rate", "grid"))
        grid: JsonValue = [[0, 0], [0, 9]]
        confirmed = await inputs.set_values("n", {"grid": grid}, expected=current)
        assert confirmed.values == {"grid": grid}
        assert confirmed.controls["grid"].revision.update == 1
        assert host.total == 27
        with pytest.raises(HostError) as invalid:
            await inputs.set_values("n", {"grid": [[1], [2, 3]]})
        assert invalid.value.code == "invalid-control"


@pytest.mark.asyncio
async def test_example_value_read_negotiates_verifies_and_selects() -> None:
    host = ExampleHost()
    async with host.client() as client:
        values = (await resolve_drivers(client, "n")).values
        assert values is not None
        read = await values.read("n", "c-grid-grid", pointer="/1/0", accept=("application/json",))
        assert read.content == ValueMedia("application/json", "3")
        assert read.revision == Revision(host.executions["c-grid"], 0)
        text = await values.read("n", "c-total-total", accept=("text/plain",))
        assert text.content == ValueMedia("text/plain", "20")
        with pytest.raises(HostError) as refused:
            await values.read("n", "c-total-total", accept=("image/png",))
        assert refused.value.code == "not-acceptable" and refused.value.status == 406
        stale = Revision(host.executions["c-rate"], 7)
        with pytest.raises(HostError) as moved:
            await values.read("n", "c-rate-rate", revision=stale)
        assert moved.value.code == "conflict"
        with pytest.raises(HostError) as missing:
            await values.read("n", "c-grid-grid", pointer="/9")
        assert missing.value.code == "not-found"


@pytest.mark.asyncio
async def test_example_value_read_rejects_a_body_that_misses_its_digest() -> None:
    host = ExampleHost()

    def tamper(request: httpx.Request) -> httpx.Response:
        response = host.handle(request)
        if "/example/values/" in request.url.path:
            return httpx.Response(200, headers=response.headers, content=b"41")
        return response

    async with HostClient(
        _URL, "grant", transport=httpx.MockTransport(tamper), adapters=(ExampleAdapter(),)
    ) as client:
        values = (await resolve_drivers(client, "n")).values
        assert values is not None
        with pytest.raises(HostError, match="example-digest"):
            await values.read("n", "c-total-total")


_LANGUAGE_CELLS = {
    "python": ("limit = 10  # 🎯 target", "10"),
    "sql": ("SELECT * FROM t WHERE name = '🙂' LIMIT 10", "10"),
    "javascript": ("const 名前 = 'x'; const limit = 10;", "10"),
    "lua": ("local s = '𝄞'; local limit = 10", "10"),
}
_scalar = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-(2**31), 2**31),
    st.text(st.characters(codec="utf-8", exclude_categories=("Cs",)), max_size=12),
)


def _utf16_range(code: str, token: str) -> tuple[int, int]:
    before = code[: code.rindex(token)]
    start = len(before.encode("utf-16-le")) // 2
    return start, start + len(token.encode("utf-16-le")) // 2


@settings(max_examples=80, deadline=None)
@given(language=st.sampled_from(sorted(_LANGUAGE_CELLS)), value=_scalar)
def test_example_syntax_rewrites_utf16_ranges_in_each_language(language: str, value: Any) -> None:
    code, token = _LANGUAGE_CELLS[language]
    start, end = _utf16_range(code, token)
    events = (
        HostEvent(
            SYNTAX,
            {
                SYNTAX: {
                    "cell_id": "c",
                    "name": "limit",
                    "language": language,
                    "range": [start, end],
                }
            },
        ),
    )
    driver = ExampleSyntaxDriver()
    plan = driver.plan(events, ("limit",))
    assert plan.cells == {"c": ("limit",)}
    rewritten = driver.rewrite(code, "c", plan, {"limit": value})
    prefix = code[: code.rindex(token)]
    suffix = code[code.rindex(token) + len(token) :]
    assert rewritten == prefix + literal(language, value) + suffix
    if language == "python":
        namespace: dict[str, Any] = {}
        exec(rewritten, namespace)
        assert namespace["limit"] == value
    if language == "javascript":
        assert json.loads(rewritten.rsplit("= ", 1)[1].removesuffix(";")) == value


def test_example_syntax_plan_names_a_missing_literal() -> None:
    with pytest.raises(HostError, match="'limit'"):
        ExampleSyntaxDriver().plan((), ("limit",))


# ---------------------------------------------------------------------------
# Recording through the example host drivers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_record_example_states_and_open_them_without_the_host(tmp_path: Path) -> None:
    host = ExampleHost()
    reads = {
        "total": ReadSpec("total", accept=("application/json",)),
        "corner": ReadSpec("grid", "/1/1", accept=("application/json",)),
        "picture": ReadSpec("total", accept=("image/png",)),
    }
    operation = ExportOperation()
    async with host.client() as client:
        discovered = await discover_states(client, "n", names=("rate",))
        # Discovery enumerates the slider's domain; the NumberGrid has none.
        assert sorted(row["rate"] for row in _plain(discovered.states).values()) == [1, 2, 3]
        assert dict(discovered.states[discovered.default_state]) == {"rate": 2}
        states = StateSpace(
            default_state="base",
            states={
                "base": {},
                "steep": {"rate": 3},
                "same": {"rate": 3, "grid": _GRID},
                "sparse": {"grid": [[0, 0], [0, 5]], "rate": 1},
            },
        )

        async def work() -> Any:
            return await record(
                client,
                "n",
                tmp_path / "recording",
                states=states,
                reads=reads,
                record_read_problems=True,
            )

        recorded = await operation.run(work)
    assert operation.snapshot.restoration == "restored"
    assert host.values == {"rate": 2, "grid": _GRID}
    assert set(host.refused) == {"not-acceptable"}
    assert recorded.default_state == "base"

    recording = open_recording(tmp_path / "recording")
    recording.verify()
    assert recording.inputs == {"grid": "control", "rate": "control"}
    assert {descriptor.names for descriptor in recording.states} == {
        ("base",),
        ("same", "steep"),
        ("sparse",),
    }
    steep = recording.state("steep")
    assert steep.names == ("same", "steep")
    assert steep.read("total").json() == 30
    assert steep.read("corner").json() == 4
    assert steep.read_problem_names == ("picture",)
    problem = steep.read_problem("picture")
    assert problem is not None
    assert (problem.problem.type, problem.problem.status) == (
        "urn:example:problem:not-acceptable",
        406,
    )
    with pytest.raises(RecordingError) as caught:
        steep.read("picture")
    assert caught.value.code == "read_problem"
    assert caught.value.problem is not None
    assert caught.value.problem.type == "urn:example:problem:not-acceptable"
    sparse = recording.state({"grid": [[0, 0], [0, 5]], "rate": 1})
    assert sparse.read("total").json() == 5
    assert sparse.read("corner").json() == 5
    snapshot = sparse.snapshot()
    assert snapshot.widgets is None
    assert set(snapshot.controls) == {"grid", "rate"}
    outputs = [
        _plain(event.data)["output"]["media"]["data"]
        for event in snapshot.events
        if event.kind == "output"
    ]
    assert outputs == ["5"]
    assert recording.state().read("total").json() == 20


_ROW = st.fixed_dictionaries(
    {},
    optional={
        "rate": st.integers(1, 3),
        "grid": st.lists(
            st.lists(st.integers(0, 9), min_size=2, max_size=2), min_size=1, max_size=2
        ),
    },
)


class AuthorEditSurvives(RuleBasedStateMachine):
    """A recorder writing through a compare-and-set host never overwrites an author edit.

    An author edit can land between the recorder's read of a binding and its
    commit. The host then refuses the stale write, and the author's value
    stays after recording and restoration. Every binding the author did not
    edit returns to its value before the recording.
    """

    def __init__(self) -> None:
        super().__init__()
        self.host = ExampleHost()
        self.directory = tempfile.TemporaryDirectory()
        self.author = 100
        self.restorations: set[str] = set()

    def teardown(self) -> None:
        self.directory.cleanup()

    def _author_value(self, name: str) -> Any:
        self.author += 1
        return [[self.author, 0]] if name == "grid" else 1 + self.author % 3

    @rule(name=st.sampled_from(["rate", "grid"]))
    def author_edits_between_recordings(self, name: str) -> None:
        self.host.write({name: self._author_value(name)})

    @rule(
        rows=st.lists(_ROW, min_size=1, max_size=3),
        edits=st.lists(st.sampled_from(["rate", "grid"]), min_size=1, max_size=3),
    )
    def record_with_concurrent_author_edits(
        self, rows: list[dict[str, Any]], edits: list[str]
    ) -> None:
        before = dict(self.host.values)
        self.host.fired.clear()
        # Each edit lands before one of the recorder's next binding writes.
        self.host.armed = [(name, self._author_value(name)) for name in edits]
        states = StateSpace(
            default_state="s0", states={f"s{index}": row for index, row in enumerate(rows)}
        )
        operation = ExportOperation()

        async def run() -> None:
            async with self.host.client() as client:

                async def work() -> Any:
                    return await record(
                        client,
                        "n",
                        Path(self.directory.name) / "recording",
                        states=states,
                        replace=True,
                    )

                try:
                    await operation.run(work)
                except HostError as error:
                    assert error.code == "conflict", error

        anyio.run(run)
        self.host.armed.clear()
        restoration = operation.snapshot.restoration
        self.restorations.add(restoration)
        assert restoration in {"not_needed", "restored", "conflict"}
        edited = dict(self.host.fired)
        for name, value in self.host.values.items():
            assert value == edited.get(name, before[name]), (name, edited, before)
        if not edited:
            assert operation.snapshot.outcome == "succeeded"

    @invariant()
    def bindings_keep_their_runtime(self) -> None:
        assert self.host.bindings()["runtime_id"] == "r1"


AuthorEditSurvives.TestCase.settings = settings(
    max_examples=25,
    stateful_step_count=4,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
test_author_edit_survives_a_compare_and_set_recording = AuthorEditSurvives.TestCase


# ---------------------------------------------------------------------------
# A Studio-style adapter: denial stays denial
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_denied_value_read_does_not_fall_back_to_scratch_execution(tmp_path: Path) -> None:
    offered = ["runtime.execute", "runtime.run", VALUE_READ]
    executed: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        route = request.url.path.removeprefix("/api/marimo/v1/")
        if "execute" in route:
            executed.append(route)
            return httpx.Response(500, json={})
        rows = [
            ("host", {"operations": offered}),
            ("project", {"id": "p", "root": None}),
            ("notebook", {"id": "n", "project_id": "p", "path": "n.py", "operations": offered[:2]}),
            ("runtime", {"id": "r", "notebook_id": "n", "marimo_version": "0.26.0"}),
        ]
        frames = "".join(f"event: {k}\ndata: {json.dumps({k: r})}\n\n" for k, r in rows)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=frames + "event: ready\ndata: {}\n\n",
        )

    transport = httpx.MockTransport(respond)
    async with HostClient(_URL, "grant", transport=transport) as plain:
        # Without the Studio-style adapter, marimo reads through scratch execution.
        assert isinstance((await resolve_drivers(plain, "n")).values, PythonScratchValueReader)
    async with HostClient(
        _URL, "grant", transport=transport, adapters=(StudioStyleAdapter(),)
    ) as client:
        assert isinstance((await resolve_drivers(client, "n")).values, DeniedDriver)
        with pytest.raises(HostError, match=VALUE_READ) as denied:
            await record(client, "n", tmp_path / "out", reads={"x": ReadSpec("x")}, widgets=False)
        assert denied.value.code == "forbidden"
    assert executed == []
    assert not (tmp_path / "out").exists()


# ---------------------------------------------------------------------------
# Registry, priority, entry points, and explicit overrides
# ---------------------------------------------------------------------------


class _Claim:
    """An adapter that claims the values slot with a marker driver."""

    def __init__(self, name: str, priority: int, *, values: bool = True) -> None:
        self.name = name
        self.priority = priority
        self.values = values
        self.bound: list[str] = []

    def bind(self, context: AdapterContext) -> HostDrivers:
        self.bound.append(context.notebook_id)
        return HostDrivers(values=_Marker(self.name) if self.values else None)


class _Marker(DeniedDriver):
    """A value reader that only records which adapter bound it."""

    def __init__(self, owner: str) -> None:
        super().__init__(f"{owner}.read")
        self.owner = owner


def _owner(drivers: HostDrivers) -> str | None:
    values = drivers.values
    return values.owner if isinstance(values, _Marker) else type(values).__name__


@pytest.mark.asyncio
async def test_registered_adapters_resolve_by_priority_then_registration_order() -> None:
    host = ExampleHost(offered=(), permitted=())
    low, tie_first, tie_second = _Claim("low", 1), _Claim("first", 5), _Claim("second", 5)
    for adapter in (low, tie_first, tie_second):
        register_adapter(adapter)
    assert [a.name for a in registered_adapters()] == ["low", "first", "second"]
    async with host.client(adapters=()) as client:
        assert _owner(await resolve_drivers(client, "n", include_entry_points=False)) == "first"
        # An explicit adapter joins the same priority order.
        explicit = _Claim("explicit", 9)
        chosen = await resolve_drivers(
            client, "n", adapters=(explicit,), include_entry_points=False
        )
        assert _owner(chosen) == "explicit"
        # Explicit drivers win every adapter for the slots they set.
        pinned = HostDrivers(values=_Marker("pinned"))
        assert (
            _owner(await resolve_drivers(client, "n", adapters=(explicit,), drivers=pinned))
            == "pinned"
        )
        unregister_adapter("first")
        unregister_adapter("second")
        assert _owner(await resolve_drivers(client, "n", include_entry_points=False)) == "low"
        # Re-registering a name replaces the earlier adapter.
        register_adapter(_Claim("low", 2, values=False))
        assert len(registered_adapters()) == 1
        assert _owner(await resolve_drivers(client, "n", include_entry_points=False)) is None or (
            _owner(await resolve_drivers(client, "n", include_entry_points=False)) == "NoneType"
        )


@pytest.mark.asyncio
async def test_author_edit_between_moves_is_refused_and_preserved() -> None:
    from marimo_export.operation import export
    from marimo_export.recorder._states import drive_states

    host = ExampleHost()
    states = StateSpace(default_state="base", states={"base": {"rate": 2}, "high": {"rate": 3}})
    operation = ExportOperation()

    async def work() -> None:
        with export() as active:
            async with (
                host.client() as client,
                drive_states(client, "n", states, ordinary=(), export=active) as driver,
            ):
                await driver.move({"rate": 2})
                # Author edits between two state moves.
                host.write({"rate": 1})
                await driver.move({"rate": 3})

    with pytest.raises(HostError) as conflict:
        await operation.run(work)
    assert conflict.value.code == "conflict"
    assert host.values["rate"] == 1
    assert operation.snapshot.outcome == "failed"
    assert operation.snapshot.restoration == "not_needed"


@pytest.mark.asyncio
async def test_atomic_cas_conflict_after_submitted_restores_phase(tmp_path: Path) -> None:
    host = ExampleHost()

    class _EagerSubmitInputDriver(ExampleInputDriver):
        async def set_values(
            self,
            notebook_id: str,
            values: Mapping[str, JsonValue],
            *,
            expected: InputSnapshot | None = None,
            key: str | None = None,
            submitted: Callable[[], None] | None = None,
        ) -> InputSnapshot:
            if submitted is not None:
                submitted()
            return await super().set_values(
                notebook_id, values, expected=expected, key=key, submitted=None
            )

    class _EagerAdapter(ExampleAdapter):
        def bind(self, context: AdapterContext) -> HostDrivers:
            bound = super().bind(context)
            return HostDrivers(
                inputs=_EagerSubmitInputDriver(context.client),
                overrides=bound.overrides,
                values=bound.values,
                resources=bound.resources,
            )

    states = StateSpace(default_state="base", states={"base": {"rate": 2}, "high": {"rate": 3}})
    operation = ExportOperation()

    async def work() -> None:
        async with host.client(adapters=(_EagerAdapter(),)) as client:
            host.armed.append(("rate", 1))
            await record(client, "n", tmp_path / "recording", states=states)

    with pytest.raises(HostError) as conflict:
        await operation.run(work)
    assert conflict.value.code == "conflict"
    assert host.values["rate"] == 1
    assert operation.snapshot.outcome == "failed"
    assert operation.snapshot.restoration == "not_needed"


@pytest.mark.asyncio
async def test_builtin_marimo_adapter_fills_the_slots_others_leave() -> None:
    host = ExampleHost(
        offered=("runtime.execute", "notebook.edit"),
        permitted=("runtime.execute",),
        marimo_version="0.26.0",
    )
    async with host.client(adapters=()) as client:
        drivers = await resolve_drivers(client, "n", include_entry_points=False)
        low_priority = _Claim("fallback", -5)
        ordered = await resolve_drivers(
            client, "n", adapters=(low_priority,), include_entry_points=False
        )
    assert MarimoAdapter().priority == 0
    assert isinstance(drivers.values, PythonScratchValueReader)
    # Offered but denied notebook.edit binds a DeniedDriver barrier.
    assert isinstance(drivers.overrides, DeniedDriver)
    assert drivers.overrides.operation == "notebook.edit"
    # Negative-priority adapters fall behind MarimoAdapter (priority 0).
    assert isinstance(ordered.values, PythonScratchValueReader)
    # Stock marimo inputs need the editor credential, which this client lacks.
    assert isinstance(drivers.inputs, UnsupportedDriver)
    with pytest.raises(HostError, match="without editor access") as refusal:
        require_driver(drivers.inputs, "set input controls")
    assert refusal.value.code == "unsupported-operation"


@pytest.mark.asyncio
async def test_marimo_adapter_binds_only_on_a_marimo_host() -> None:
    operations = ("runtime.execute", "notebook.edit")

    async def bound(host: ExampleHost, name: str | None = None) -> tuple[str, ...]:
        async with host.client(adapters=(), name=name) as client:
            drivers = await resolve_drivers(client, "n", include_entry_points=False)
        return tuple(
            type(getattr(drivers, slot)).__name__
            for slot in ("inputs", "overrides", "values", "resources")
        )

    other = ExampleHost(offered=operations)
    # A runtime that reports no marimo version gets no Python from marimo's drivers.
    assert await bound(other) == ("NoneType",) * 4
    marimo = ("UnsupportedDriver", "PythonAstOverrideDriver", "PythonScratchValueReader")
    reported = ExampleHost(offered=operations, marimo_version="0.26.0")
    assert await bound(reported) == (*marimo, "MarimoResourceReader")
    # A discovery record named marimo identifies the host before its runtime starts.
    assert await bound(other, name="marimo") == (*marimo, "MarimoResourceReader")
    # An explicitly named other host never opts into marimo's drivers through a
    # runtime version, which can describe an unrelated engine.
    assert await bound(reported, name="other-host") == ("NoneType",) * 4


@pytest.mark.asyncio
async def test_explicit_drivers_bind_on_a_named_non_marimo_host() -> None:
    host = ExampleHost(offered=("runtime.execute", "notebook.edit"), marimo_version="0.26.0")
    pinned = _Marker("pinned")
    async with host.client(adapters=(), name="other-host") as client:
        drivers = await resolve_drivers(
            client,
            "n",
            drivers=HostDrivers(values=pinned),
            include_entry_points=False,
        )
    assert drivers.values is pinned
    assert drivers.resources is None


class _Closing:
    """An adapter that closes the file slot as unsupported and denies value reads."""

    name = "closing"
    priority = 10

    def bind(self, context: AdapterContext) -> HostDrivers:
        return HostDrivers(
            values=DeniedDriver("example.value.read"),
            resources=UnsupportedDriver("notebook files"),
        )


@pytest.mark.asyncio
async def test_closed_drivers_keep_their_slot_and_refuse() -> None:
    host = ExampleHost(offered=("runtime.execute",), marimo_version="0.26.0")
    async with host.client(adapters=(_Closing(),)) as client:
        drivers = await resolve_drivers(client, "n", include_entry_points=False)
        with pytest.raises(HostError) as unsupported:
            await client.read_file("n", "public/logo.png")
        with pytest.raises(HostError) as denied:
            await client.read_value("n", "c-total-total")
    assert isinstance(drivers.resources, UnsupportedDriver)
    assert isinstance(drivers.values, DeniedDriver)
    assert (unsupported.value.code, unsupported.value.status) == ("unsupported-operation", 501)
    assert "notebook files" in str(unsupported.value)
    assert (denied.value.code, denied.value.status) == ("forbidden", 403)
    assert not any("public" in request or "execute" in request for request in host.requests)


class _LinkingHost(ExampleHost):
    """An example host whose `total` names a path in marimo's public-file convention."""

    @property
    def total(self) -> Any:
        return {"logo": "public/logo.png", "href": "@file/9-chart.png"}


@pytest.mark.asyncio
async def test_a_host_without_a_resource_reader_records_values_that_name_paths(
    tmp_path: Path,
) -> None:
    host = _LinkingHost()
    async with host.client() as client:
        recording = await record(
            client,
            "n",
            tmp_path / "recording",
            reads={"total": ReadSpec("total", accept=("application/json",))},
        )
    state = recording.state()
    assert state.read("total").json() == {"logo": "public/logo.png", "href": "@file/9-chart.png"}
    assert state.file_paths == ()
    assert not any("logo" in request for request in host.requests)


class _Plain(ExampleAdapter):
    """The example adapter with a value reader that declares no read features."""

    def bind(self, context: AdapterContext) -> HostDrivers:
        bound = super().bind(context)
        reader = ExampleValueReader(context.client)
        reader.features = ()
        return HostDrivers(inputs=bound.inputs, overrides=bound.overrides, values=reader)


class _DeclaredTransforms(ExampleAdapter):
    """The example adapter with a value reader that runs only the transforms it declares."""

    declared = Transform("lambda grid: grid[:1]")

    def bind(self, context: AdapterContext) -> HostDrivers:
        bound = super().bind(context)
        reader = ExampleValueReader(context.client)

        def check(reads: Mapping[str, ReadSpec], rules: Sequence[Rules]) -> None:
            for name, spec in reads.items():
                if spec.transform is not None and spec.transform != self.declared:
                    raise HostError(
                        "unsupported-operation", f"Read {name!r} has an undeclared transform."
                    )

        reader.check = check
        return HostDrivers(inputs=bound.inputs, overrides=bound.overrides, values=reader)


@pytest.mark.parametrize(
    ("adapter", "read", "needs"),
    [
        (ExampleAdapter(), ReadSpec("grid", transform=Transform("lambda v: v")), "python"),
        (_Plain(), ReadSpec("grid", "/0/0"), "pointer"),
        (
            _DeclaredTransforms(),
            ReadSpec("grid", transform=Transform("lambda grid: grid[:2]")),
            "undeclared transform",
        ),
        (ExampleAdapter(), ReadSpec("total", accept=("image/png",), size=Size(200, 100)), "size"),
    ],
)
@pytest.mark.asyncio
async def test_a_plan_needing_an_unsupported_read_is_refused_before_inputs_change(
    tmp_path: Path, adapter: HostAdapter, read: ReadSpec, needs: str
) -> None:
    host = ExampleHost()
    states = StateSpace(default_state="steep", states={"steep": {"rate": 3}})
    async with host.client(adapters=(adapter,)) as client:
        with pytest.raises(HostError) as refused:
            await record(client, "n", tmp_path / "out", states=states, reads={"cell": read})
    assert refused.value.code == "unsupported-operation"
    assert "'cell'" in str(refused.value) and needs in str(refused.value)
    assert not any(request.startswith("POST") for request in host.requests)
    assert host.values["rate"] == 2
    assert not (tmp_path / "out").exists()


@pytest.mark.asyncio
async def test_a_live_read_the_reader_refuses_never_reaches_the_value_route() -> None:
    host = ExampleHost()
    spec = ReadSpec("grid", transform=Transform("lambda grid: grid[:2]"))
    async with host.client(adapters=(_DeclaredTransforms(),)) as client:
        with pytest.raises(HostError) as refused:
            await read_value(client, "n", spec)
    assert refused.value.code == "unsupported-operation"
    assert not any("value" in request for request in host.requests)


@pytest.mark.asyncio
async def test_control_writes_expect_the_revisions_the_input_driver_reported(
    tmp_path: Path,
) -> None:
    host = ExampleHost()
    states = StateSpace(default_state="base", states={"base": {}, "steep": {"rate": 3}})
    async with host.client() as client:
        recording = await record(
            client,
            "n",
            tmp_path / "recording",
            states=states,
            reads={"total": ReadSpec("total", accept=("application/json",))},
        )
    assert recording.state("steep").read("total").json() == 30
    assert host.refused == []
    # The move to 3 and the restoration to 2 each committed once.
    assert (host.values["rate"], host.commits["rate"]) == (2, 42)


def test_open_recording_missing_manifest_reports_not_found(tmp_path: Path) -> None:
    with pytest.raises(RecordingError) as missing:
        open_recording(tmp_path)
    assert missing.value.code == "not_found"


def test_register_adapter_checks_the_adapter_shape() -> None:
    with pytest.raises(TypeError):
        register_adapter(object())  # ty: ignore[invalid-argument-type]  # pyrefly: ignore[bad-argument-type]
    with pytest.raises(ValueError):
        register_adapter(_Claim("", 1))


@pytest.mark.asyncio
async def test_installed_adapters_load_from_entry_points(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "studio_style_plugin.py").write_text(
        "from external_adapters import StudioStyleAdapter\n"
        "class Plugin(StudioStyleAdapter):\n"
        "    name = 'installed'\n",
        encoding="utf-8",
    )
    info = tmp_path / "studio_style_plugin-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: studio-style-plugin\nVersion: 1.0\n", encoding="utf-8"
    )
    (info / "entry_points.txt").write_text(
        "[marimo_export.experimental.adapters]\ninstalled = studio_style_plugin:Plugin\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    offered = ["runtime.execute", VALUE_READ]

    def respond(request: httpx.Request) -> httpx.Response:
        rows = [
            ("host", {"operations": offered}),
            ("project", {"id": "p", "root": None}),
            ("notebook", {"id": "n", "project_id": "p", "path": "n.py", "operations": offered}),
        ]
        frames = "".join(f"event: {k}\ndata: {json.dumps({k: r})}\n\n" for k, r in rows)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=frames + "event: ready\ndata: {}\n\n",
        )

    transport = httpx.MockTransport(respond)
    async with HostClient(_URL, "grant", transport=transport, name="marimo") as client:
        installed = await resolve_drivers(client, "n")
        skipped = await resolve_drivers(client, "n", include_entry_points=False)
    assert type(installed.values).__name__ == "StudioValueReader"
    assert isinstance(skipped.values, PythonScratchValueReader)


# ---------------------------------------------------------------------------
# Launching any Host Protocol v1 server
# ---------------------------------------------------------------------------


_FAKE_HOST = textwrap.dedent(
    """
    import json, os, sys, threading
    from datetime import datetime, timezone
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from pathlib import Path

    import psutil

    served, directory, marker = Path(sys.argv[1]), Path(sys.argv[3]), Path(sys.argv[4])
    port = int(sys.argv[2])
    secret = sys.stdin.readline().strip()
    marker.write_text(json.dumps({"pid": os.getpid(), "secret": secret}))
    operations = ["runtime.start", "runtime.run"]
    rows = [
        ("host", {"operations": operations}),
        ("project", {"id": "p", "root": str(served.parent.resolve())}),
        ("notebook", {"id": "n", "project_id": "p", "path": served.name, "operations": operations}),
    ]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            route = self.path.split("?")[0]
            authorized = self.headers.get("Authorization") == "Bearer token"
            if not authorized or route != "/api/marimo/v1/events":
                self.send_response(401 if self.path.startswith("/api") else 404)
                self.end_headers()
                return
            body = "".join(f"event: {k}\\ndata: {json.dumps({k: r})}\\n\\n" for k, r in rows)
            body = (body + "event: ready\\ndata: {}\\n\\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    started = datetime.fromtimestamp(psutil.Process().create_time(), timezone.utc).isoformat()
    record = {
        "version": 1,
        "process": {"pid": os.getpid(), "started_at": started},
        "name": "fake",
        "url": f"http://127.0.0.1:{port}/api/marimo/v1",
        "token": "token",
    }
    fd = os.open(directory / "fake.json", os.O_WRONLY | os.O_CREAT, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(record, stream)
    server.serve_forever()
    """
)


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "posix", reason="POSIX discovery directory permissions")
async def test_subprocess_launcher_runs_any_v1_host_and_cleans_it_up(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    notebook = project / "book.py"
    notebook.write_text("# a notebook another host serves\n", encoding="utf-8")
    script = tmp_path / "fake_host.py"
    script.write_text(_FAKE_HOST, encoding="utf-8")
    state = tmp_path / "state"
    marker = tmp_path / "marker.json"
    environment = {**os.environ, "XDG_STATE_HOME": str(state)}
    records = state / "marimo" / "hosts-v1"
    launcher = SubprocessLauncher(
        (sys.executable, str(script), "{notebook}", "{port}", str(records), str(marker)),
        pass_secret=True,
    )
    async with open_host(
        notebook, launcher=launcher, environment=environment, startup_timeout=20
    ) as (host, ids):
        assert ids == ("n",)
        assert host.editor_access
        served = host.owns("n")
        assert served
        started = json.loads(marker.read_text(encoding="utf-8"))
        assert started["secret"]
        assert psutil.pid_exists(started["pid"])
        catalog = await host.snapshot(kinds=("notebook",))
        root = Path(next(e.data["notebook"]["path"] for e in catalog if e.kind == "notebook"))
        assert root.name == "book.py"
    with anyio.fail_after(10):
        while psutil.pid_exists(started["pid"]):
            if psutil.Process(started["pid"]).status() == psutil.STATUS_ZOMBIE:
                break
            await anyio.sleep(0.05)


def test_subprocess_launcher_requires_a_port_template() -> None:
    with pytest.raises(ValueError, match="port"):
        SubprocessLauncher(("host", "{notebook}"))
    notebook = Path("/work/book.py")
    command = SubprocessLauncher(
        ("host", "--port={port}", "{notebook}"), environment={"A": "1"}
    ).command(notebook, port=4000, secret="s")
    assert command.argv == ("host", "--port=4000", str(notebook))
    assert command.stdin == b"" and command.access_token is None
    assert dict(command.environment) == {"A": "1"}


def test_subprocess_launcher_serves_the_folder_that_holds_the_notebook(tmp_path: Path) -> None:
    launcher = SubprocessLauncher(("host", "serve", "{folder}", "--port", "{port}"))
    book = tmp_path / "book.js"
    book.touch()
    assert launcher.command(book, port=4000, secret="s").argv[2] == str(tmp_path)
    assert launcher.command(tmp_path, port=4000, secret="s").argv[2] == str(tmp_path)
