from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from unittest.mock import patch

import pytest
from marimo_export._remote.host import HostClient
from marimo_export.errors import TransportError


def _event(name: str, value: Mapping[str, object], key: str | None = None) -> bytes:
    payload = {name: value, "request_id": key}
    return f"event: {name}\ndata: {json.dumps(payload)}\n\n".encode()


def test_execution_collects_latest_stdout_items_for_accepted_scratch_run() -> None:
    host = HostClient("http://localhost:1234/api/marimo/v1", token="local", timeout=1)
    key = ""

    def stream() -> Iterator[bytes]:
        yield _event("ready", {})
        yield _event("execution", {"id": "e", "cell_id": None, "run_id": "mine"}, key)
        other = {"kind": "text", "stream": "stdout", "text": "unrelated"}
        yield _event(
            "console", {"id": "a", "execution_id": "else", "seq": 0, "content": other}, key
        )
        for item_id, seq, text in [("a", 0, "4"), ("b", 1, "\n"), ("a", 0, "42")]:
            yield _event(
                "console",
                {
                    "id": item_id,
                    "execution_id": "e",
                    "seq": seq,
                    "content": {"kind": "text", "stream": "stdout", "text": text},
                },
                key,
            )
        state = {"status": "completed", "outcome": {"kind": "succeeded"}}
        yield _event("run", {"id": "mine", "state": state}, key)

    @contextmanager
    def response(
        method: str, path: str, deadline: float, **kwargs: object
    ) -> Iterator[Iterator[bytes]]:
        nonlocal key
        if method == "GET":
            yield stream()
        else:
            assert path == "notebooks/n/runtime/execute"
            assert kwargs["body"] == {"code": "print(42)"}
            key = str(kwargs["key"])
            yield iter([b'{"id":"mine"}'])

    with patch.object(host, "_response", response):
        assert host.execute("n", "print(42)") == "42\n"


def test_lost_or_reset_execution_stream_cancels_accepted_run() -> None:
    host = HostClient("http://localhost:1234/api/marimo/v1", token="local", timeout=1)
    cancelled = []

    @contextmanager
    def response(
        method: str, path: str, deadline: float, **kwargs: object
    ) -> Iterator[Iterator[bytes]]:
        if method == "GET":
            yield iter([_event("ready", {}), _event("reset", {})])
        elif method == "DELETE":
            cancelled.append(path)
            yield iter([b'{"id":"ours"}'])
        else:
            yield iter([b'{"id":"ours"}'])

    with patch.object(host, "_response", response), pytest.raises(TransportError, match="reset"):
        host.execute("n", "print(42)")
    assert cancelled == ["notebooks/n/runtime/runs/ours"]


@pytest.mark.parametrize("own_progress", [True, False])
def test_cell_run_waits_while_its_executions_make_progress(own_progress: bool) -> None:
    host = HostClient("http://localhost:1234/api/marimo/v1", token="local", timeout=1)
    now = 0.0
    key = ""

    def stream() -> Iterator[bytes]:
        nonlocal now
        yield _event("cell", {"id": "a", "etag": "first"})
        yield _event("document", {"order": ["a"]})
        yield _event("ready", {})
        now = 0.7
        yield _event(
            "execution",
            {"id": "e", "cell_id": "a", "run_id": "mine", "state": {"status": "running"}},
            key,
        )
        now = 1.3
        if own_progress:
            yield _event("output", {"id": "o", "execution_id": "e"}, key)
        else:
            yield _event("output", {"id": "other", "execution_id": "unrelated"}, key)
            yield _event("run", {"id": "mine", "state": {"status": "running"}}, "unrelated")
            yield b": ping\n\n"
        now = 1.9
        yield _event(
            "run",
            {"id": "mine", "state": {"status": "completed", "outcome": {"kind": "succeeded"}}},
            key,
        )

    @contextmanager
    def response(
        method: str, path: str, deadline: object, **kwargs: object
    ) -> Iterator[Iterator[bytes]]:
        nonlocal key
        if method == "GET":
            yield stream()
        else:
            key = str(kwargs["key"])
            yield iter([b'{"id":"mine"}'])

    with (
        patch.object(host, "_response", response),
        patch("marimo_export._remote.host.time.monotonic", side_effect=lambda: now),
    ):
        if own_progress:
            host.run_cells("n")
        else:
            with pytest.raises(TransportError) as error:
                host.run_cells("n")
            assert error.value.code == "host_timeout"


@pytest.mark.parametrize("restart_during_submission", [False, True])
def test_borrowed_execution_detects_a_replaced_runtime(restart_during_submission: bool) -> None:
    host = HostClient("http://localhost:1234/api/marimo/v1", token="local", timeout=1)
    mutations = []

    @contextmanager
    def response(
        method: str, path: str, deadline: object, **kwargs: object
    ) -> Iterator[Iterator[bytes]]:
        if method == "GET":
            runtime = {
                "id": "chosen" if restart_during_submission else "new",
                "state": {"status": "ready"},
            }
            yield iter([_event("runtime", runtime), _event("ready", {})])
        else:
            mutations.append((method, path))
            yield iter([b'{"id":"mine","runtime_id":"new"}'])

    with patch.object(host, "_response", response), pytest.raises(TransportError) as caught:
        host.execute("n", "print(42)", runtime_id="chosen")

    assert caught.value.code == "runtime_changed"
    if restart_during_submission:
        assert mutations == [
            ("POST", "notebooks/n/runtime/execute"),
            ("DELETE", "notebooks/n/runtime/runs/mine"),
        ]
    else:
        assert mutations == []
