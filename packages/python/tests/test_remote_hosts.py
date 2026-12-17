from __future__ import annotations

import json
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from marimo_export.cli import main
from marimo_export.host import HostClient, HostError, connect_host
from marimo_export.host.experimental import (
    PythonScratchValueReader,
    UnsupportedDriver,
    require_driver,
    resolve_drivers,
)

_NOTEBOOK = "project:book"
_OPERATIONS = ["runtime.start", "runtime.run", "runtime.execute", "notebook.edit"]
_DECISION = {
    "id": "editor-1",
    "prompt": "Another user holds this notebook's editor.",
    "options": [
        {"id": "cancel", "label": "Cancel"},
        {"id": "takeover", "label": "Take over"},
        {"id": "temporary", "label": "Use a temporary runtime"},
    ],
}


@dataclass
class Request:
    method: str
    target: str
    headers: dict[str, str]
    body: bytes


@dataclass
class FakeHost:
    """A host API served on loopback whose catalog lists a notebook without a file.

    `unavailable` answers that many of the next requests with 503 and
    `retry_after`. `decide` makes a runtime start without decisions answer
    with a decision-required problem. `redirect` answers every request with a
    redirect to that URL. `problem` answers every request with that problem
    document. `slow` delays each answer after the 503s by that many seconds.
    """

    prefix: str = "/api/host/v1"
    unavailable: int = 0
    retry_after: str | None = "0"
    decide: bool = False
    redirect: str | None = None
    status: int | None = None
    problem: dict | None = None
    slow: float = 0
    requests: list[Request] = field(default_factory=list)

    def answer(self, request: Request) -> tuple[int, dict[str, str], bytes]:
        self.requests.append(request)
        if self.redirect is not None:
            return 307, {"Location": self.redirect}, b""
        if self.status is not None:
            return self.status, {}, b""
        if self.problem is not None:
            body = json.dumps(self.problem).encode()
            return self.problem["status"], {"Content-Type": "application/problem+json"}, body
        if self.unavailable:
            self.unavailable -= 1
            headers = {} if self.retry_after is None else {"Retry-After": self.retry_after}
            return 503, headers, b""
        time.sleep(self.slow)
        # A proxy receives an absolute target, and a host receives its path.
        target = request.target
        if "://" in target:
            target = "/" + target.split("://", 1)[1].partition("/")[2]
        api = target.partition("?")[0].removeprefix(self.prefix)
        if request.method == "GET" and api == "/events":
            return self.stream(
                ("host", {"host": {"operations": _OPERATIONS}}),
                ("project", {"project": {"id": "project", "root": None}}),
                (
                    "notebook",
                    {
                        "notebook": {
                            "id": _NOTEBOOK,
                            "project_id": "project",
                            "name": "Book",
                            "path": None,
                            "operations": _OPERATIONS,
                        }
                    },
                ),
            )
        if request.method == "GET" and api == "/notebooks/project%3Abook/events":
            return self.stream(
                (
                    "runtime",
                    {
                        "runtime": {
                            "id": "session:runtime",
                            "notebook_id": _NOTEBOOK,
                            "marimo_version": "0.26.0",
                            "state": {"status": "ready"},
                        }
                    },
                ),
            )
        if request.method == "PUT" and api == "/notebooks/project%3Abook/runtime":
            if self.decide and not json.loads(request.body).get("decisions"):
                problem = {
                    "type": "urn:marimo:problem:decision-required",
                    "title": "Decision required",
                    "status": 409,
                    "detail": "Another user holds this notebook's editor.",
                    "decisions": [_DECISION],
                }
                return (
                    409,
                    {"Content-Type": "application/problem+json"},
                    json.dumps(problem).encode(),
                )
            runtime = {
                "id": "session:runtime",
                "notebook_id": _NOTEBOOK,
                "state": {"status": "ready"},
            }
            return 200, {"Content-Type": "application/json"}, json.dumps(runtime).encode()
        return 404, {}, b""

    @staticmethod
    def stream(*records: tuple[str, dict]) -> tuple[int, dict[str, str], bytes]:
        body = b"".join(
            f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode() for kind, data in records
        )
        # A remote host sends heartbeat comments between records.
        body = b": heartbeat\n\n" + body + b"id: cursor-1\nevent: ready\ndata: {}\n\n"
        return 200, {"Content-Type": "text/event-stream"}, body


@contextmanager
def serve(host: FakeHost) -> Generator[str, None, None]:
    """Serve `host` on a loopback port and yield its origin."""

    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            request = Request(
                self.command,
                self.path,
                {name.lower(): value for name, value in self.headers.items()},
                self.rfile.read(length),
            )
            status, headers, body = host.answer(request)
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            # A client that gave up on a slow answer has closed its socket.
            with suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(body)

        do_GET = do_PUT = do_POST = do_DELETE = _handle

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize(
    "url",
    [
        "https://hub.example.com/api/host/v1",
        "https://hub.example.com:8443/team/api/host/v1/",
        "http://127.0.0.1:2718/api/marimo/v1",
        "http://127.0.0.2:2718/api/marimo/v1",
        "http://[::1]:2718/api/marimo/v1",
        "http://localhost:2718/api/marimo/v1",
    ],
)
def test_https_and_loopback_http_host_urls_are_accepted(url: str) -> None:
    assert HostClient(url, "token").api_url == url.rstrip("/")


@pytest.mark.parametrize(
    "url",
    ["http://hub.example.com/api/host/v1", "http://192.168.1.4:2718/api/host/v1"],
)
def test_cleartext_http_outside_loopback_needs_an_explicit_opt_in(url: str) -> None:
    with pytest.raises(ValueError, match="must use https"):
        HostClient(url, "token")
    assert HostClient(url, "token", allow_insecure_http=True).api_url == url


@pytest.mark.parametrize(
    "url",
    [
        "ftp://hub.example.com/api/host/v1",
        "https:///api/host/v1",
        "https://user:secret@hub.example.com/api/host/v1",
        "https://hub.example.com/api/host/v1?token=secret",
        "https://hub.example.com/api/host/v1#fragment",
        "https://hub.example.com/api/../host/v1",
        "https://hub.example.com/api/%2e%2e/host/v1",
        "https://hub.example.com/api/host/v1 ",
        "https://hub.example.com/api\\host/v1",
        "https://hub.example.com:0/api/host/v1",
    ],
)
def test_host_urls_that_change_the_request_line_are_refused(url: str) -> None:
    with pytest.raises(ValueError, match="host API URL"):
        HostClient(url, "token", allow_insecure_http=True)


def test_editor_access_needs_a_marimo_api_url() -> None:
    with pytest.raises(ValueError, match="/api/marimo/v1"):
        HostClient("https://hub.example.com/api/host/v1", "token", access_token="editor")


@pytest.mark.asyncio
async def test_a_url_host_selects_notebooks_by_id_under_its_own_api_path() -> None:
    host = FakeHost()
    with serve(host) as origin:
        client = await connect_host(origin + "/api/host/v1", "secret")
        async with client:
            assert await client.operations(_NOTEBOOK) == frozenset(_OPERATIONS)
            runtime = await client.start(_NOTEBOOK)
            assert await client.resolve(Path("book.py")) is None
            assert await client.notebook_files() == ()
            with pytest.raises(HostError) as missing:
                await client.notebook_path(_NOTEBOOK)
    assert runtime["notebook_id"] == _NOTEBOOK
    assert missing.value.code == "not-found"
    # The notebook ID travels as one percent-encoded path segment.
    assert ("PUT", "/api/host/v1/notebooks/project%3Abook/runtime") in {
        (request.method, request.target) for request in host.requests
    }
    assert {request.headers["authorization"] for request in host.requests} == {"Bearer secret"}


@pytest.mark.asyncio
async def test_marimo_drivers_that_need_a_file_or_the_editor_refuse_with_the_reason() -> None:
    with serve(FakeHost()) as origin:
        async with HostClient(origin + "/api/host/v1", "secret") as client:
            drivers = await resolve_drivers(client, _NOTEBOOK, include_entry_points=False)
            with pytest.raises(HostError) as unread:
                await client.read_file(_NOTEBOOK, "public/logo.png")
    # Scratch reads go through runtime.execute, which the host grants.
    assert isinstance(drivers.values, PythonScratchValueReader)
    assert isinstance(drivers.inputs, UnsupportedDriver)
    with pytest.raises(HostError, match="/api/marimo/v1") as uncontrolled:
        require_driver(drivers.inputs, "set input controls")
    assert uncontrolled.value.code == "unsupported-operation"
    assert unread.value.code == "unsupported-operation"
    assert "/api/marimo/v1" in str(unread.value)


@pytest.mark.asyncio
async def test_marimo_inputs_refuse_a_notebook_without_a_file() -> None:
    with serve(FakeHost(prefix="/api/marimo/v1")) as origin:
        async with HostClient(origin + "/api/marimo/v1", "secret", access_token="editor") as client:
            drivers = await resolve_drivers(client, _NOTEBOOK, include_entry_points=False)
    with pytest.raises(HostError, match="without a file") as refusal:
        require_driver(drivers.inputs, "set input controls")
    assert refusal.value.code == "unsupported-operation"


@pytest.mark.asyncio
async def test_an_unavailable_host_gets_the_same_request_and_key_again() -> None:
    host = FakeHost(unavailable=2)
    with serve(host) as origin:
        async with HostClient(origin + "/api/host/v1", "secret") as client:
            runtime = await client.start(_NOTEBOOK, key="start-1")
    assert runtime["state"]["status"] == "ready"
    attempts = [(r.method, r.target, r.headers["idempotency-key"], r.body) for r in host.requests]
    assert len(attempts) == 3
    assert len(set(attempts)) == 1


@pytest.mark.asyncio
async def test_an_unavailable_catalog_is_read_again() -> None:
    host = FakeHost(unavailable=1)
    with serve(host) as origin:
        async with HostClient(origin + "/api/host/v1", "secret") as client:
            assert await client.operations() == frozenset(_OPERATIONS)
    assert [request.method for request in host.requests] == ["GET", "GET"]


@pytest.mark.asyncio
async def test_a_retry_waits_for_the_hosts_retry_after() -> None:
    host = FakeHost(unavailable=1, retry_after="1")
    with serve(host) as origin:
        async with HostClient(origin + "/api/host/v1", "secret") as client:
            started = time.monotonic()
            await client.start(_NOTEBOOK)
            waited = time.monotonic() - started
    assert len(host.requests) == 2
    assert waited >= 1


@pytest.mark.asyncio
@pytest.mark.parametrize("retry_after", ["60", "date", None])
async def test_retries_end_within_the_request_timeout(retry_after: str | None) -> None:
    if retry_after == "date":
        retry_after = format_datetime(datetime.now(timezone.utc) + timedelta(minutes=1), True)
    host = FakeHost(unavailable=100, retry_after=retry_after)
    with serve(host) as origin:
        async with HostClient(origin + "/api/host/v1", "secret", timeout=2.5) as client:
            started = time.monotonic()
            with pytest.raises(HostError) as unavailable:
                await client.start(_NOTEBOOK)
            waited = time.monotonic() - started
    assert unavailable.value.code == "unavailable"
    assert unavailable.value.status == 503
    assert waited < 2.5
    # A wait that would end past the timeout is not started. Without
    # Retry-After, the backoff waits 1 s, then 2 s, past the 2.5 s timeout.
    assert len(host.requests) == (2 if retry_after is None else 1)


@pytest.mark.asyncio
async def test_a_key_in_the_request_headers_makes_it_retryable() -> None:
    host = FakeHost(unavailable=1)
    with serve(host) as origin:
        async with HostClient(origin + "/api/host/v1", "secret") as client:
            runtime = await client.request(
                "PUT",
                "notebooks/project%3Abook/runtime",
                body={},
                headers={"Idempotency-Key": "start-1"},
            )
    assert runtime["state"]["status"] == "ready"
    assert [request.headers["idempotency-key"] for request in host.requests] == ["start-1"] * 2


@pytest.mark.asyncio
async def test_a_retry_waits_for_headers_only_until_the_request_timeout() -> None:
    host = FakeHost(unavailable=1, retry_after="1", slow=5)
    with serve(host) as origin:
        async with HostClient(origin + "/api/host/v1", "secret", timeout=2) as client:
            started = time.monotonic()
            with pytest.raises(HostError) as late:
                # `response` has no caller deadline of its own.
                async with client.response("PUT", "notebooks/project%3Abook/runtime", key="k"):
                    pass
            waited = time.monotonic() - started
    assert late.value.code == "timeout"
    assert len(host.requests) == 2
    # The retry starts after 1 s and gets the remaining second, not a fresh 2 s.
    assert waited < 2.5


@pytest.mark.asyncio
async def test_a_request_without_a_key_is_sent_once() -> None:
    host = FakeHost(unavailable=1)
    with serve(host) as origin:
        async with HostClient(origin + "/api/host/v1", "secret") as client:
            with pytest.raises(HostError) as unavailable:
                await client.request("POST", f"notebooks/{_NOTEBOOK}/custom")
    assert unavailable.value.code == "unavailable"
    assert len(host.requests) == 1


@pytest.mark.asyncio
async def test_a_decision_required_start_returns_the_choices_for_a_new_request() -> None:
    host = FakeHost(decide=True)
    with serve(host) as origin:
        async with HostClient(origin + "/api/host/v1", "secret") as client:
            with pytest.raises(HostError) as asked:
                await client.start(_NOTEBOOK)
            await client.start(_NOTEBOOK, decisions={"editor-1": "takeover"})
    assert asked.value.code == "decision-required"
    assert asked.value.problem is not None
    assert asked.value.problem["decisions"] == [_DECISION]
    assert asked.value.status == 409
    first, second = host.requests
    assert first.headers["idempotency-key"] != second.headers["idempotency-key"]
    assert json.loads(second.body) == {"decisions": {"editor-1": "takeover"}}


@pytest.mark.asyncio
async def test_a_redirect_keeps_the_credentials_at_the_configured_host() -> None:
    elsewhere = FakeHost()
    with (
        serve(elsewhere) as target,
        serve(FakeHost(redirect=target + "/api/host/v1/events")) as origin,
    ):
        async with HostClient(origin + "/api/host/v1", "secret") as client:
            with pytest.raises(HostError) as redirected:
                await client.operations()
    assert redirected.value.status == 307
    assert elsewhere.requests == []


@pytest.mark.asyncio
async def test_a_loopback_host_bypasses_the_proxy_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proxy = FakeHost()
    with serve(proxy) as proxy_origin, serve(FakeHost()) as origin:
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            monkeypatch.setenv(name, proxy_origin)
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        async with HostClient(origin + "/api/host/v1", "secret") as client:
            assert await client.operations() == frozenset(_OPERATIONS)
    assert proxy.requests == []


@pytest.mark.asyncio
async def test_a_remote_host_follows_the_proxy_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proxy = FakeHost()
    with serve(proxy) as proxy_origin:
        monkeypatch.setenv("HTTP_PROXY", proxy_origin)
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        url = "http://hub.invalid/api/host/v1"
        async with HostClient(url, "secret", allow_insecure_http=True) as client:
            assert await client.operations() == frozenset(_OPERATIONS)
    [request] = proxy.requests
    assert request.target.startswith(url + "/events")
    assert request.headers["authorization"] == "Bearer secret"


@pytest.mark.asyncio
async def test_an_immediate_retry_after_still_waits_between_requests() -> None:
    host = FakeHost(unavailable=100, retry_after="0")
    with serve(host) as origin:
        async with HostClient(origin + "/api/host/v1", "secret", timeout=1) as client:
            with pytest.raises(HostError):
                await client.start(_NOTEBOOK)
    assert 2 <= len(host.requests) <= 4


def test_capture_keeps_the_host_token_out_of_a_host_problem(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    problem = {
        "type": "urn:marimo:problem:unauthorized",
        "title": "Token hub-secret was revoked",
        "status": 401,
        "detail": "Bearer hub-secret is not valid.",
        "hub-secret": ["hub-secret"],
    }
    with serve(FakeHost(problem=problem)) as origin:
        monkeypatch.setenv("MARIMO_EXPORT_HOST_TOKEN", "hub-secret")
        output = str(tmp_path / "capture")
        status = main(["capture", origin + "/api/host/v1", _NOTEBOOK, "--output", output, "--json"])
    captured = capsys.readouterr()
    assert status == 3
    error = json.loads(captured.out)["error"]
    assert error["code"] == "unauthorized"
    assert error["problem"]["status"] == 401
    assert "hub-secret" not in captured.out + captured.err


def test_capture_from_a_host_url_needs_the_host_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.delenv("MARIMO_EXPORT_HOST_TOKEN", raising=False)
    url = "https://hub.example.com/api/host/v1"
    output = str(tmp_path / "capture")
    assert main(["capture", url, _NOTEBOOK, "--output", output, "--json"]) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["code"] == "invalid_arguments"
    assert "MARIMO_EXPORT_HOST_TOKEN" in error["message"]


def test_capture_sends_the_host_token_and_keeps_it_out_of_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    host = FakeHost(status=401)
    with serve(host) as origin:
        monkeypatch.setenv("MARIMO_EXPORT_HOST_TOKEN", "hub-secret")
        # marimo's editor token applies to marimo API URLs alone.
        monkeypatch.setenv("MARIMO_EXPORT_ACCESS_TOKEN", "editor-secret")
        output = str(tmp_path / "capture")
        status = main(["capture", origin + "/api/host/v1", _NOTEBOOK, "--output", output, "--json"])
    captured = capsys.readouterr()
    assert status == 3
    assert json.loads(captured.out)["error"]["code"] == "unauthorized"
    assert "hub-secret" not in captured.out + captured.err
    assert {request.headers["authorization"] for request in host.requests} == {"Bearer hub-secret"}
