from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from marimo_export import ReadSpec
from marimo_export.errors import SpecError
from marimo_export.standalone import RecordingPlan
from marimo_export.values import Rules, Transform


@pytest.mark.parametrize("format", ["json", "yaml"])
def test_recording_plan_expands_matrix_and_retains_named_read(format: str, tmp_path: Path) -> None:
    plan = {
        "default_state": "weekly",
        "states": {"weekly": {"days": 7}},
        "matrix": {"days": [7, 14]},
        "outputs": [],
        "reads": {
            "total": {"variable": "summary", "pointer": "/total", "accept": ["application/json"]}
        },
    }
    path = tmp_path / f"record.{format}"
    path.write_text((json.dumps if format == "json" else yaml.safe_dump)(plan), encoding="utf-8")
    loaded = RecordingPlan.from_file(path)
    assert loaded.states is not None
    assert loaded.states.default_state == "weekly"
    assert dict(loaded.states.states["matrix-000001"]) == {"days": 14}
    assert loaded.reads == {"total": ReadSpec("summary", "/total", accept=("application/json",))}
    assert loaded.outputs == ()


def test_recording_plan_loads_transforms_and_rules_beside_the_plan(tmp_path: Path) -> None:
    (tmp_path / "plans").mkdir()
    (tmp_path / "views.py").write_text("def top(rows):\n    return rows[:3]\n", "utf-8")
    (tmp_path / "rules.py").write_text("def register(rules):\n    pass\n", "utf-8")
    path = tmp_path / "plans" / "plan.yaml"
    path.write_text(
        "rules: [../rules.py]\n"
        "reads:\n"
        "  top: {variable: rows, transform: '../views.py:top', accept: [application/json]}\n"
        "  count: {variable: rows, transform: 'lambda rows: len(rows)'}\n",
        encoding="utf-8",
    )

    loaded = RecordingPlan.from_file(path)

    assert loaded.rules == (Rules("def register(rules):\n    pass\n"),)
    assert loaded.reads["top"].transform == Transform(
        "def top(rows):\n    return rows[:3]\n", "top"
    )
    assert loaded.reads["count"].transform == Transform("lambda rows: len(rows)")


@pytest.mark.parametrize(
    "text",
    [
        "rules: [missing.py]",
        "reads: {count: {variable: count, transform: 'missing.py:top'}}",
        "reads: {count: {variable: count, transform: ''}}",
        "reads: {}\nreads: {}",
        "states: {a: {x: 1}}",
        "reads: {count: {variable: count, typo: true}}",
        "reads: {count: {variable: count, accept: application/json}}",
        "reads: {count: {variable: count, pointer: field}}",
        "include_code: 'false'",
        "outputs: ['a', 'a']",
        "limits: {member_bytes: -1}",
    ],
)
def test_recording_plan_refuses_invalid_options(text: str, tmp_path: Path) -> None:
    path = tmp_path / "plan.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SpecError):
        RecordingPlan.from_file(path)
