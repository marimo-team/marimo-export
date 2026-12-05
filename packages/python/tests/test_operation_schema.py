from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import anyio
import pytest
from jsonschema import Draft202012Validator
from marimo_export import RecordingPlan, record_notebook
from marimo_export.cli import main
from marimo_export.errors import ExportCancelled
from marimo_export.operation import ExportOperation

_ROOT = Path(__file__).resolve().parents[3]
_PROTOCOL = _ROOT / "protocols" / "operation"
_QUICKSTART = _ROOT / "examples" / "quickstart"
_COMMAND = Path(sys.executable).with_name(
    "marimo-export.exe" if sys.platform == "win32" else "marimo-export"
)
_SCHEMA = json.loads((_PROTOCOL / "operation.v1.json").read_text("utf-8"))
_SNAPSHOT = Draft202012Validator(_SCHEMA)
_EVENT = Draft202012Validator({**_SCHEMA, "$ref": "#/$defs/event"})
_TRACE = [
    json.loads(line)
    for line in (_PROTOCOL / "fixtures" / "record.jsonl").read_text("utf-8").splitlines()
]
_CASES = json.loads((_PROTOCOL / "cases.json").read_text("utf-8"))


def _stream(lines: list[dict[str, Any]]) -> None:
    """Check `lines` as one complete `--events` stream that skipped no transition."""
    for line in lines:
        _EVENT.validate(line)
    assert [line["sequence"] for line in lines] == list(range(len(lines)))
    assert len({line["export_id"] for line in lines}) == 1
    assert [line["kind"] == "finished" for line in lines] == [False] * (len(lines) - 1) + [True]


def _mutated(case: dict[str, Any]) -> dict[str, Any]:
    line = copy.deepcopy(_TRACE[case["line"]])
    line.update(case["merge"])
    for name in case.get("remove", ()):
        del line[name]
    return line


def _events(stdout: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in stdout.splitlines()]


def test_schema_is_a_valid_draft_2020_12_schema() -> None:
    Draft202012Validator.check_schema(_SCHEMA)


def test_recorded_trace_is_one_complete_event_stream() -> None:
    _stream(_TRACE)
    assert (_TRACE[-1]["outcome"], _TRACE[-1]["result"]["states"]) == ("succeeded", 2)


@pytest.mark.parametrize("case", _CASES["cases"], ids=lambda case: case["name"])
def test_schema_rejects_invalid_event(case: dict[str, Any]) -> None:
    assert not _EVENT.is_valid(_mutated(case))


@pytest.mark.parametrize("case", _CASES["valid"], ids=lambda case: case["name"])
def test_schema_accepts_valid_event(case: dict[str, Any]) -> None:
    _EVENT.validate(_mutated(case))


def test_snapshot_cancelled_before_run_matches_the_schema() -> None:
    operation = ExportOperation()

    async def observe() -> list[dict[str, Any]]:
        async with operation.subscribe() as updates:
            operation.cancel()
            with pytest.raises(ExportCancelled):
                await operation.run(anyio.sleep_forever)
            return [update.wire() async for update in updates]

    wires = anyio.run(observe)
    for wire in wires:
        _SNAPSHOT.validate(wire)
    assert [(wire["kind"], wire["outcome"]) for wire in wires] == [
        ("created", "pending"),
        ("cancel", "pending"),
        ("finished", "cancelled"),
    ]


def test_cli_failure_stream_matches_the_schema(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "out").mkdir()
    arguments = ["record", str(_QUICKSTART / "report.py"), "--output", str(tmp_path / "out")]
    assert main([*arguments, "--events"]) == 7
    lines = _events(capsys.readouterr().out)
    _stream(lines)
    assert lines[-1]["error"] == {"code": "destination_exists"}


@pytest.mark.application
def test_python_snapshots_match_the_schema(tmp_path: Path) -> None:
    operation = ExportOperation()
    plan = RecordingPlan.from_file(_QUICKSTART / "report.plan.yaml")

    async def observe() -> list[dict[str, Any]]:
        wires = []
        async with operation.subscribe(limit=1024) as updates, anyio.create_task_group() as group:
            group.start_soon(
                operation.run,
                lambda: record_notebook(_QUICKSTART / "report.py", tmp_path / "out", plan=plan),
            )
            async for update in updates:
                wires.append(update.wire())
        return wires

    wires = anyio.run(observe)
    for wire in wires:
        _SNAPSHOT.validate(wire)
    assert [wire["sequence"] for wire in wires] == list(range(len(wires)))
    assert {wire["kind"] for wire in wires} >= {"host", "state", "progress", "publication"}
    assert wires[-1]["outcome"] == "succeeded"


@pytest.mark.application
def test_cli_event_streams_match_the_schema(tmp_path: Path) -> None:
    plan = tmp_path / "missing.plan.json"
    plan.write_text(
        json.dumps(
            {
                "default_state": "weekly",
                "states": {"weekly": {}, "monthly": {"days": 30}},
                "reads": {"absent": {"variable": "absent"}},
            }
        ),
        "utf-8",
    )
    runs = {
        name: subprocess.run(
            [
                str(_COMMAND),
                "record",
                str(_QUICKSTART / "report.py"),
                "--plan",
                str(plan_file),
                "--output",
                str(tmp_path / name),
                "--events",
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        for name, plan_file in (
            ("succeeded", _QUICKSTART / "report.plan.yaml"),
            ("failed", plan),
        )
    }
    succeeded = _events(runs["succeeded"].stdout)
    failed = _events(runs["failed"].stdout)
    for lines in (succeeded, failed):
        _stream(lines)
    assert (runs["succeeded"].returncode, succeeded[-1]["result"]["states"]) == (0, 2)
    assert runs["failed"].returncode == 3
    assert failed[-1]["error"] == {"code": "not_found"}
    assert failed[-1]["read_failures"] == [
        {"state": "weekly", "read": "absent", "code": "not_found", "consequence": "fatal"}
    ]
