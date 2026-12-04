from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from marimo_export.cli import main
from marimo_export.host.marimo import MarimoLauncher
from marimo_export.recording import open_recording

_FIXTURE = Path(__file__).resolve().parents[3] / "protocols/recording/fixtures/report"


def test_verify_reports_the_recording(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["verify", str(_FIXTURE), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "ok": True,
        "result": {"path": str(_FIXTURE), "states": 2, "default": "weekly"},
    }


def test_verify_reports_invalid_recording(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    (tmp_path / "recording.json").write_text("{}", encoding="utf-8")
    assert main(["verify", str(tmp_path), "--json"]) == 6
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "recording_invalid"


def test_rejected_cli_credential_is_redacted(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["capture", "h", "n", "--output", "out", "--access-token=secret-test", "--json"]) == 2
    )
    captured = capsys.readouterr()
    assert "secret-test" not in captured.out + captured.err
    assert json.loads(captured.out)["error"]["code"] == "invalid_arguments"


@pytest.mark.application
def test_cli_records_and_inspects_external_notebook(tmp_path: Path) -> None:
    source = tmp_path / "src"
    source.mkdir()
    notebook = source / "analysis.py"
    notebook.write_text(
        "import marimo\napp = marimo.App()\n"
        "@app.cell\ndef _():\n    summary = {'total':42}\n    return (summary,)\n"
        "if __name__ == '__main__':\n    app.run()\n",
        encoding="utf-8",
    )
    plan = tmp_path / "plan.yaml"
    plan.write_text(
        "outputs: []\nreads:\n"
        "  count: {variable: summary, pointer: /total, accept: [application/json]}\n",
        encoding="utf-8",
    )
    bin_dir = Path(sys.executable).parent
    command = bin_dir / ("marimo-export.exe" if sys.platform == "win32" else "marimo-export")
    environment = {**os.environ, "PATH": os.pathsep.join((str(bin_dir), os.environ["PATH"]))}

    def cli(*args: str) -> dict:
        result = subprocess.run(
            [str(command), *args, "--json"],
            env=environment,
            check=True,
            text=True,
            capture_output=True,
            timeout=90,
        )
        return json.loads(result.stdout)["result"]

    assert [v["name"] for v in cli("inspect", str(notebook))["variables"]] == ["summary"]
    destination = tmp_path / "out"
    created = cli("record", str(notebook), "--plan", str(plan), "--output", str(destination))
    assert created == cli("verify", str(destination))
    recording = open_recording(destination)
    assert recording.outputs == ()
    assert recording.state().read("count").bytes == b"42"


@pytest.mark.application
@pytest.mark.asyncio
async def test_capture_uses_the_discovered_host_without_owning_its_runtime(tmp_path: Path) -> None:
    from marimo_export.host import discover_hosts, open_host

    project = tmp_path / "project"
    project.mkdir()
    notebook = project / "number.py"
    notebook.write_text(
        "import marimo\napp = marimo.App()\n@app.cell\ndef _():\n"
        "    answer = 17\n    answer\n    return (answer,)\n",
        encoding="utf-8",
    )
    plan = tmp_path / "read.json"
    plan.write_text(
        json.dumps({"reads": {"number": {"variable": "answer", "accept": ["application/json"]}}}),
        encoding="utf-8",
    )
    destination = tmp_path / "capture"
    async with open_host(notebook, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))) as (
        host,
        (notebook_id,),
    ):
        await host.start(notebook_id)
        await host.run_cells(notebook_id)
        record = next(item for item in discover_hosts() if item.url == host.api_url)
        command = Path(sys.executable).with_name(
            "marimo-export.exe" if sys.platform == "win32" else "marimo-export"
        )
        captured = await asyncio.create_subprocess_exec(
            str(command),
            "capture",
            record.id,
            notebook_id,
            "--output",
            str(destination),
            "--plan",
            str(plan),
            "--json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(captured.communicate(), timeout=90)
        assert captured.returncode == 0, (stdout, stderr)
        assert json.loads(stdout)["result"]["path"] == str(destination)
        runtime = next(
            event.data["runtime"]
            for event in await host.snapshot(notebook_id, kinds=("runtime",))
            if event.kind == "runtime"
        )
        assert runtime["state"]["status"] == "ready"
    recording = open_recording(destination)
    assert recording.state().read("number").bytes == b"17"


@pytest.mark.parametrize("replace_source", [False, True], ids=["occupied", "source-parent"])
def test_rejected_destination_prevents_notebook_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    replace_source: bool,
) -> None:
    source = tmp_path / "notebook"
    source.mkdir()
    sibling = source / "inputs.txt"
    sibling.write_text("authored input", encoding="utf-8")
    notebook = source / "analysis.py"
    marker = tmp_path / "executed"
    notebook.write_text(
        "import marimo\napp = marimo.App()\n@app.cell\ndef _():\n"
        f"    from pathlib import Path\n    Path({str(marker)!r}).touch()\n    return\n",
        encoding="utf-8",
    )
    authored = notebook.read_bytes()
    destination = source if replace_source else tmp_path / "recorded"
    destination.mkdir(exist_ok=True)
    monkeypatch.setenv(
        "PATH", os.pathsep.join((str(Path(sys.executable).parent), os.environ["PATH"]))
    )
    args = ["record", str(notebook), "--output", str(destination), "--json"]
    if replace_source:
        args.append("--replace")
    assert main(args) == 7
    expected = "destination_invalid" if replace_source else "destination_exists"
    assert json.loads(capsys.readouterr().out)["error"]["code"] == expected
    assert notebook.read_bytes() == authored
    assert sibling.read_text(encoding="utf-8") == "authored input"
    assert not marker.exists()


@pytest.mark.application
@pytest.mark.parametrize("command", ["record", "inspect"])
@pytest.mark.parametrize(
    ("flags", "shared"), [((), True), (("--no-share-cache",), False)], ids=["default", "opt-out"]
)
def test_owned_host_shares_the_cell_cache_with_the_notebook_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    flags: tuple[str, ...],
    shared: bool,
) -> None:
    monkeypatch.delenv("PYTHONPYCACHEPREFIX", raising=False)
    monkeypatch.setenv(
        "PATH", os.pathsep.join((str(Path(sys.executable).parent), os.environ["PATH"]))
    )
    source = tmp_path / "notebook"
    source.mkdir()
    notebook = source / "analysis.py"
    notebook.write_text(
        "import marimo\napp = marimo.App()\n@app.cell\ndef _():\n"
        "    total = 42\n    return (total,)\n",
        encoding="utf-8",
    )
    output = ("--output", str(tmp_path / "recording")) if command == "record" else ()
    assert main([command, str(notebook), *output, "--cache-cells", *flags, "--json"]) == 0
    cache = source / "__marimo__" / "cache"
    assert (cache.is_dir() and any(path.is_file() for path in cache.rglob("*"))) is shared
