from __future__ import annotations

import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from marimo_export._cli.observe import Lines
from marimo_export.cli import main

_COMMAND = Path(sys.executable).with_name(
    "marimo-export.exe" if sys.platform == "win32" else "marimo-export"
)
_ENVIRONMENT = {
    **os.environ,
    "PATH": os.pathsep.join((str(_COMMAND.parent), os.environ["PATH"])),
}


def _events(stdout: str) -> list[dict]:
    lines = [json.loads(line) for line in stdout.splitlines()]
    assert lines[0]["sequence"] == 0
    assert lines[0]["outcome"] == "pending"
    assert {line["version"] for line in lines} == {1}
    assert len({line["export_id"] for line in lines}) == 1
    sequences = [line["sequence"] for line in lines]
    assert sequences == sorted(set(sequences))
    assert all(line["outcome"] in ("pending", "running") for line in lines[:-1])
    return lines


def _notebook(path: Path, body: str = "    total = 42\n    return (total,)\n") -> Path:
    path.write_text(f"import marimo\napp = marimo.App()\n@app.cell\ndef _():\n{body}", "utf-8")
    return path


def test_events_end_with_the_command_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    notebook = _notebook(tmp_path / "analysis.py")
    (tmp_path / "out").mkdir()
    assert main(["record", str(notebook), "--output", str(tmp_path / "out"), "--events"]) == 7
    captured = capsys.readouterr()
    last = _events(captured.out)[-1]
    assert last["outcome"] == "failed"
    assert last["error"]["code"] == "destination_exists"
    assert "result" not in last
    assert captured.err == ""


@pytest.mark.parametrize(
    "arguments",
    [["record", "--events"], ["capture", "h", "n", "--events"], ["verify", ".", "--events"]],
    ids=["missing-arguments", "missing-output", "unsupported-command"],
)
def test_events_report_usage_errors_as_a_failed_operation(
    capsys: pytest.CaptureFixture[str], arguments: list[str]
) -> None:
    assert main(arguments) == 2
    captured = capsys.readouterr()
    last = _events(captured.out)[-1]
    assert (last["outcome"], last["error"]["code"]) == ("failed", "invalid_arguments")
    assert captured.err.startswith("usage: marimo-export")


def test_stream_keeps_host_diagnostic_text_private(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from marimo_export.host import HostError

    async def denied(args):
        raise HostError("forbidden", "confidential notebook value")

    monkeypatch.setattr("marimo_export.cli.run", denied)
    assert main(["capture", "h", "n", "--output", "out", "--events"]) == 3
    captured = capsys.readouterr()
    assert "confidential notebook value" not in captured.out + captured.err
    assert _events(captured.out)[-1]["error"] == {"code": "forbidden"}


def test_command_restores_callers_signal_handler(tmp_path: Path) -> None:
    def handler(signum, frame):
        pass

    previous = signal.signal(signal.SIGTERM, handler)
    try:
        main(["verify", str(tmp_path), "--json"])
        assert signal.getsignal(signal.SIGTERM) is handler
    finally:
        signal.signal(signal.SIGTERM, previous)


def test_json_and_events_are_exclusive(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["record", "n.py", "--output", "out", "--events", "--json"]) == 2
    message = "argument --json: not allowed with argument --events"
    assert json.loads(capsys.readouterr().out) == {
        "ok": False,
        "error": {
            "code": "invalid_arguments",
            "message": message,
            "problem": {
                "type": "urn:marimo-export:problem:invalid_arguments",
                "title": "Invalid arguments",
                "status": 400,
                "detail": message,
            },
        },
    }


def test_human_failure_without_a_terminal_writes_only_the_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    notebook = _notebook(tmp_path / "analysis.py")
    destination = tmp_path / "out"
    destination.mkdir()
    assert main(["record", str(notebook), "--output", str(destination)]) == 7
    assert capsys.readouterr() == ("", f"error: destination already exists: {destination}\n")


def test_closed_reader_ends_the_command_quietly(tmp_path: Path) -> None:
    notebook = _notebook(tmp_path / "analysis.py")
    (tmp_path / "out").mkdir()
    process = subprocess.Popen(
        [str(_COMMAND), "record", str(notebook), "--output", str(tmp_path / "out"), "--events"],
        env=_ENVIRONMENT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    process.stdout.close()
    stderr = process.stderr.read()
    assert process.wait(timeout=60) == 141
    assert stderr == b""


class _StalledReader(io.StringIO):
    def __init__(self) -> None:
        super().__init__()
        self.reading = threading.Event()

    def write(self, text: str) -> int:
        self.reading.wait()
        return super().write(text)


def test_stalled_reader_keeps_the_newest_updates_without_blocking_writers() -> None:
    stream = _StalledReader()
    lines = Lines(stream, limit=4)
    started = time.monotonic()
    for index in range(1000):
        lines.put(f"{index}\n")
    assert time.monotonic() - started < 1
    stream.reading.set()
    lines.close()
    written = stream.getvalue().splitlines()
    assert written == ["0", "996", "997", "998", "999"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX pseudo-terminal")
def test_terminal_progress_goes_to_standard_error(tmp_path: Path) -> None:
    import pty

    notebook = _notebook(tmp_path / "analysis.py")
    destination = tmp_path / "out"
    destination.mkdir()
    controller, terminal = pty.openpty()
    chunks: list[bytes] = []

    def read() -> None:
        while True:
            try:
                chunk = os.read(controller, 4096)
            except OSError:
                return
            if not chunk:
                return
            chunks.append(chunk)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        result = subprocess.run(
            [str(_COMMAND), "record", str(notebook), "--output", str(destination)],
            env=_ENVIRONMENT,
            stdout=subprocess.PIPE,
            stderr=terminal,
            timeout=60,
        )
    finally:
        os.close(terminal)
    reader.join(5)
    os.close(controller)
    stderr = b"".join(chunks).decode()
    assert result.returncode == 7
    assert result.stdout == b""
    assert "\r\x1b[Kpending" in stderr
    assert stderr.endswith(f"\r\x1b[Kerror: destination already exists: {destination}\r\n")


@pytest.mark.application
def test_events_end_with_the_recording_result(tmp_path: Path) -> None:
    notebook = _notebook(tmp_path / "analysis.py")
    destination = tmp_path / "out"
    recorded = subprocess.run(
        [str(_COMMAND), "record", str(notebook), "--output", str(destination), "--events"],
        env=_ENVIRONMENT,
        text=True,
        capture_output=True,
        timeout=90,
    )
    assert recorded.returncode == 0, recorded.stderr
    last = _events(recorded.stdout)[-1]
    assert last["outcome"] == "succeeded"
    assert last["result"] == {"path": str(destination), "states": 1, "default": "default"}
    assert "error" not in last


@pytest.mark.application
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.parametrize(
    ("stop", "status", "code"),
    [(signal.SIGINT, 130, "interrupted"), (signal.SIGTERM, 143, "terminated")],
    ids=["interrupt", "terminate"],
)
def test_stopped_recording_cancels_and_closes_the_host(
    tmp_path: Path, stop: signal.Signals, status: int, code: str
) -> None:
    marker = tmp_path / "kernel.pid"
    notebook = _notebook(
        tmp_path / "slow.py",
        "    import os, pathlib, time\n"
        f"    pathlib.Path({str(marker)!r}).write_text(str(os.getpid()))\n"
        "    time.sleep(60)\n    return\n",
    )
    destination = tmp_path / "out"
    process = subprocess.Popen(
        [str(_COMMAND), "record", str(notebook), "--output", str(destination), "--events"],
        env=_ENVIRONMENT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 60
    while not marker.exists() or not marker.read_text():
        assert time.monotonic() < deadline and process.poll() is None
        time.sleep(0.1)
    kernel = int(marker.read_text())
    process.send_signal(stop)
    stdout, stderr = process.communicate(timeout=60)
    assert process.returncode == status, stderr
    last = _events(stdout)[-1]
    assert (last["outcome"], last["code"], last["error"]["code"]) == ("cancelled", code, code)
    assert not destination.exists()
    deadline = time.monotonic() + 10
    while True:
        try:
            os.kill(kernel, 0)
        except ProcessLookupError:
            break
        assert time.monotonic() < deadline, "the notebook kernel outlived the command"
        time.sleep(0.1)


# The command signals itself once its work runs, and again during cleanup.
_SIGNALLED = """
import os, sys, anyio
from marimo_export import cli
from marimo_export._diagnostics import record_cleanup_failure
from marimo_export.host import HostError

signum = int(sys.argv[1])

async def work(args):
    os.kill(os.getpid(), signum)
    try:
        await anyio.sleep_forever()
    except BaseException as error:
        with anyio.CancelScope(shield=True):
            os.kill(os.getpid(), signum)
            await anyio.sleep(0.2)
        record_cleanup_failure(error, "restore notebook input state", HostError("conflict", "left"))
        print("cleanup finished", file=sys.stderr)
        raise

cli.run = work
sys.exit(cli.main(sys.argv[2:]))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.parametrize("mode", ["human", "json", "events"])
@pytest.mark.parametrize(
    ("stop", "status", "code", "message"),
    [
        (signal.SIGINT, 130, "interrupted", "Operation interrupted."),
        (signal.SIGTERM, 143, "terminated", "Operation terminated."),
    ],
    ids=["interrupt", "terminate"],
)
def test_signal_finishes_cleanup_and_reports_one_code(
    tmp_path: Path, mode: str, stop: signal.Signals, status: int, code: str, message: str
) -> None:
    script = tmp_path / "signalled.py"
    script.write_text(_SIGNALLED, "utf-8")
    flags = [] if mode == "human" else [f"--{mode}"]
    process = subprocess.run(
        [sys.executable, str(script), str(int(stop)), "record", "n.py", "--output", "out", *flags],
        env=_ENVIRONMENT,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert process.returncode == status, process.stderr
    # A repeated signal leaves the shielded cleanup running to its end.
    assert "cleanup finished" in process.stderr
    reported = f"{message} restore notebook input state also failed: HostError"
    if mode == "human":
        assert process.stdout == ""
        assert process.stderr.endswith(f"error: {reported}\n")
    elif mode == "json":
        error = json.loads(process.stdout)["error"]
        assert (error["code"], error["message"]) == (code, reported)
        assert error["problem"]["detail"] == reported
    else:
        events = _events(process.stdout)
        assert [line["kind"] for line in events].count("cancel") == 1
        last = events[-1]
        assert last["cancel_requested"]
        assert (last["outcome"], last["code"]) == ("cancelled", code)
        assert last["error"] == {"code": code}
        assert process.stderr.endswith("cleanup finished\n")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.skipif(
    threading.current_thread() is not threading.main_thread(),
    reason="signal handlers run on the main thread",
)
@pytest.mark.parametrize("mode", ["json", "events"])
def test_signal_during_argument_parsing_reports_its_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], mode: str
) -> None:
    class Parser:
        def parse_args(self, arguments: list[str]) -> None:
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(5)
            pytest.fail("the signal did not stop parsing")

    monkeypatch.setattr("marimo_export.cli.parser", Parser)
    assert main(["record", "n.py", "--output", "out", f"--{mode}"]) == 143
    out = capsys.readouterr().out
    if mode == "json":
        error = json.loads(out)["error"]
        assert (error["code"], error["message"]) == ("terminated", "Operation terminated.")
    else:
        last = _events(out)[-1]
        assert (last["outcome"], last["code"], last["error"]) == (
            "cancelled",
            "terminated",
            {"code": "terminated"},
        )


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.skipif(
    threading.current_thread() is not threading.main_thread(),
    reason="signal handlers run on the main thread",
)
def test_signal_decides_the_status_of_work_that_fails_after_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import anyio
    from marimo_export.host import HostError

    async def rejected(args):
        os.kill(os.getpid(), signal.SIGTERM)
        # A confirmation the cancellation cannot interrupt fails on its own.
        with anyio.CancelScope(shield=True):
            await anyio.sleep(0.1)
            raise HostError("value-rejected", "'n' did not settle at the requested value.")

    monkeypatch.setattr("marimo_export.cli.run", rejected)
    assert main(["capture", "h", "n", "--output", "out", "--json"]) == 143
    error = json.loads(capsys.readouterr().out)["error"]
    assert (error["code"], error["message"]) == (
        "terminated",
        "Operation terminated. 'n' did not settle at the requested value.",
    )
