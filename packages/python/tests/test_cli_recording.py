from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from marimo_export.cli import main
from marimo_export.host import MarimoLauncher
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


def _read_error(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict[str, object]]:
    status = main(["read", *args, "--json"])
    return status, json.loads(capsys.readouterr().out)["error"]


def test_read_takes_a_notebook_file_or_a_running_host(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    notebook = tmp_path / "accounts.py"
    both = _read_error(capsys, str(notebook), "total", "--host", "h", "--notebook-id", "n")
    neither = _read_error(capsys, "total")

    for status, error in (both, neither):
        assert (status, error["code"]) == (2, "invalid_arguments")


def test_read_from_a_running_host_needs_no_notebook_file(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    status, error = _read_error(capsys, "total", "--host", "absent", "--notebook-id", "n")

    assert (status, error["code"]) == (3, "not_found")
    problem = error["problem"]
    assert isinstance(problem, dict)
    assert (problem["status"], problem["detail"]) == (404, error["message"])
    assert problem["type"] and problem["title"]


@pytest.mark.parametrize("option", ["--rules", "--transform"])
def test_read_names_a_missing_rules_or_transform_file(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, option: str
) -> None:
    missing = tmp_path / "views.py"
    value = str(missing) if option == "--rules" else f"{missing}:top"

    status, error = _read_error(capsys, str(tmp_path / "nb.py"), "total", option, value)

    assert (status, error["code"]) == (2, "invalid_arguments")
    assert error["message"] == f"Cannot read {missing}: No such file or directory."
    problem = error["problem"]
    assert isinstance(problem, dict) and problem["status"] == 400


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
@pytest.mark.parametrize(
    ("output", "address"), [("--json", "id"), ("--events", "id"), ("--json", "url")]
)
async def test_capture_uses_the_running_host_without_owning_its_runtime(
    tmp_path: Path, output: str, address: str
) -> None:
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
        environment = dict(os.environ)
        environment.pop("MARIMO_EXPORT_HOST_TOKEN", None)
        if address == "url":
            environment["MARIMO_EXPORT_HOST_TOKEN"] = record.token
        captured = await asyncio.create_subprocess_exec(
            str(command),
            "capture",
            record.id if address == "id" else record.url,
            notebook_id,
            "--output",
            str(destination),
            "--plan",
            str(plan),
            output,
            env=environment,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(captured.communicate(), timeout=90)
        assert captured.returncode == 0, (stdout, stderr)
        last = json.loads(stdout.splitlines()[-1])
        assert last["result"]["path"] == str(destination)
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


_ACCOUNTS = """import marimo
app = marimo.App()


@app.cell
def _():
    class Owner:
        def __init__(self):
            self.name = "Ada"

    summary = {"days": 7, "rows": [{"day": 1, "total": 3}, {"day": 2, "total": 6}]}
    account = {"owner": Owner()}
    return account, summary


if __name__ == "__main__":
    app.run()
"""


def _accounts(tmp_path: Path) -> Path:
    notebook = tmp_path / "accounts.py"
    notebook.write_text(_ACCOUNTS, encoding="utf-8")
    return notebook


@pytest.mark.application
def test_read_prints_one_json_result_for_a_transformed_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    notebook = _accounts(tmp_path)
    rules = tmp_path / "rules.py"
    rules.write_text(
        "def register(rules):\n    rules.data('__main__:Owner', lambda owner: owner.name)\n",
        encoding="utf-8",
    )
    transform = "lambda rows: [row['total'] for row in rows]"

    assert (
        main(
            [
                "read",
                str(notebook),
                "summary",
                "--pointer",
                "/rows",
                "--transform",
                transform,
                "--json",
            ]
        )
        == 0
    )
    totals = json.loads(capsys.readouterr().out)
    assert main(["read", str(notebook), "account", "--rules", str(rules), "--json"]) == 0
    account = json.loads(capsys.readouterr().out)

    result = totals["result"]
    assert totals["ok"] is True
    assert result["text"] == "[3,6]"
    assert (result["variable"], result["pointer"], result["accept"]) == (
        "summary",
        "/rows",
        ["application/json"],
    )
    assert result["accepted"] == result["media"]["mimetype"] == "application/json"
    assert result["transform"]["language"] == "python"
    assert result["media"]["size"] == 5
    assert (result["output"], result["base64"]) == (None, None)
    assert set(result["revision"]) == {"execution_id", "update"}
    assert account["result"]["text"] == '{"owner":"Ada"}'


@pytest.mark.application
def test_read_shows_a_labeled_view_and_writes_bytes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    notebook = _accounts(tmp_path)
    output = tmp_path / "rows.arrow"
    arrow = "application/vnd.apache.arrow.stream"

    assert main(["read", str(notebook), "summary", "--pointer", "/days"]) == 0
    shown = capsys.readouterr().out.splitlines()
    assert (
        main(
            [
                "read",
                str(notebook),
                "summary",
                "--pointer",
                "/rows",
                "--accept",
                arrow,
                "-o",
                str(output),
            ]
        )
        == 0
    )
    written = capsys.readouterr().out.splitlines()

    assert shown[0] == "Variable  summary"
    assert shown[1] == "Pointer   /days"
    assert shown[2].startswith("Revision  ") and shown[2].endswith(" update 0")
    assert shown[3:] == ["Media     application/json, 1 B", "", "7"]
    assert written[3] == f"Media     {arrow}, {output.stat().st_size} B"
    assert written[4] == f"Written   {output}"
    import pyarrow as pa

    assert pa.ipc.open_stream(output.read_bytes()).read_all().to_pylist() == [
        {"day": 1, "total": 3},
        {"day": 2, "total": 6},
    ]


@pytest.mark.application
def test_read_failure_shows_the_path_and_fix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    notebook = _accounts(tmp_path)

    assert main(["read", str(notebook), "account"]) == 3
    human = capsys.readouterr().err
    assert main(["read", str(notebook), "account", "--json"]) == 3
    failure = json.loads(capsys.readouterr().out)["error"]

    fix = 'rules.data("__main__:Owner", lambda value: {"name": value.name})'
    assert "  Path       /owner\n" in human
    assert f"  Fix        {fix}\n" in human
    assert failure["code"] == "not_acceptable"
    problem = failure["problem"]
    assert (problem["status"], problem["detail"]) == (406, failure["message"])
    assert {key: problem[key] for key in ("path", "value_type", "accept", "available", "fix")} == {
        "path": "/owner",
        "value_type": "__main__:Owner",
        "accept": ["application/json"],
        "available": ["*/*"],
        "fix": fix,
    }


@pytest.mark.application
def test_read_reports_a_nondeterministic_transform_as_a_conflict(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    notebook = _accounts(tmp_path)
    transform = "lambda summary: __import__('uuid').uuid4().hex"

    assert main(["read", str(notebook), "summary", "--transform", transform, "--json"]) == 3
    failure = json.loads(capsys.readouterr().out)["error"]

    assert failure["code"] == "nondeterministic"
    assert (failure["problem"]["type"], failure["problem"]["status"]) == (
        "urn:marimo:problem:nondeterministic",
        409,
    )
