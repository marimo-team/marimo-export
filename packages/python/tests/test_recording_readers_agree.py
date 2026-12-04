from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from marimo_export.recording import RecordingError, open_recording

_ROOT = Path(__file__).resolve().parents[3]
_FIXTURES = _ROOT / "protocols" / "recording" / "fixtures"
_JS = _ROOT / "packages" / "js"
_VP = shutil.which("vp", path=str(_ROOT / "node_modules" / ".bin"))
_VALUES: tuple[Any, ...] = (
    None,
    False,
    True,
    0,
    -1,
    1.5,
    2**53,
    "",
    "x",
    "c1",
    "c2",
    [],
    {},
    ["c2"],
    {"kind": "x"},
    "*/*",
    "application/json",
    {"language": "python", "sha256": "0" * 64},
)


def _load(path: Path) -> Any:
    return json.loads(path.read_bytes())


def _paths(node: Any, prefix: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    paths = [prefix]
    if isinstance(node, dict):
        for key, child in node.items():
            paths.extend(_paths(child, (*prefix, key)))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            paths.extend(_paths(child, (*prefix, index)))
    return paths


@dataclass(frozen=True)
class Mutation:
    fixture: str
    state: int | None
    path: tuple[Any, ...]
    operation: str
    value: Any


_DIGEST = "7fca1b25d7b12e9b3181993608da506c34e00b556bbcd1c7502787c310278741"
_READ_FIELDS = (
    Mutation("values-only", 0, ("reads", "total", "accepted"), "replace", "image/png"),
    Mutation("values-only", 0, ("reads", "display", "accepted"), "replace", "text/plain"),
    Mutation("values-only", 0, ("reads", "doubled", "accepted"), "replace", "*/*"),
    Mutation("values-only", 0, ("read_problems", "missing", "accepted"), "replace", "*/*"),
    Mutation("values-only", 0, ("reads", "total", "accepted"), "delete", None),
    Mutation("values-only", 0, ("reads", "doubled", "transform", "sha256"), "delete", None),
    Mutation("values-only", 0, ("reads", "doubled", "transform", "language"), "delete", None),
    Mutation("values-only", 0, ("reads", "doubled", "transform"), "replace", None),
    Mutation("values-only", 0, ("reads", "doubled", "transform"), "extend", "lambda s: s"),
    Mutation("values-only", 0, ("reads", "total"), "extend", True),
    Mutation("values-only", 0, ("read_problems", "missing"), "extend", True),
    Mutation("values-only", None, ("provenance", "rules", 0, "sha256"), "delete", None),
    Mutation("values-only", None, ("provenance", "rules", 0), "extend", "rules.py"),
    Mutation("values-only", None, ("provenance", "rules"), "delete", None),
    Mutation("report", None, ("provenance", "rules"), "replace", None),
    Mutation("report", 0, ("reads", "total", "transform"), "replace", {"language": "python"}),
)
_VALID_READ_FIELDS = (
    Mutation("values-only", 0, ("reads", "doubled", "transform"), "delete", None),
    Mutation("values-only", None, ("provenance", "rules"), "replace", []),
    Mutation(
        "report",
        0,
        ("reads", "total", "transform"),
        "replace",
        {"language": "python", "sha256": _DIGEST},
    ),
)


@st.composite
def _mutations(draw: st.DrawFn) -> Mutation:
    fixture = draw(st.sampled_from(sorted(path.name for path in _FIXTURES.iterdir())))
    manifest = _load(_FIXTURES / fixture / "recording.json")
    state = draw(st.none() | st.integers(0, len(manifest["states"]) - 1))
    document = manifest
    if state is not None:
        digest = manifest["states"][state]["state"]["sha256"]
        document = _load(_FIXTURES / fixture / "states" / f"{digest}.json")
    paths = _paths(document)
    path = draw(st.sampled_from(paths[1:]))
    operation = draw(st.sampled_from(["replace", "delete", "extend"]))
    donor = draw(st.sampled_from(paths))
    node = document
    for key in donor:
        node = node[key]
    value = draw(st.sampled_from(_VALUES) | st.just(node))
    return Mutation(fixture, state, path, operation, value)


def _write(case: Mutation, directory: Path) -> None:
    shutil.copytree(_FIXTURES / case.fixture, directory)
    manifest = _load(directory / "recording.json")
    document = manifest
    ref = manifest["states"][case.state]["state"] if case.state is not None else None
    if ref is not None:
        document = _load(directory / "states" / f"{ref['sha256']}.json")
    parent = document
    for key in case.path[:-1]:
        parent = parent[key]
    key = case.path[-1]
    if case.operation == "replace":
        parent[key] = case.value
    elif case.operation == "delete":
        del parent[key]
    elif isinstance(parent[key], dict):
        parent[key]["org.example.extra"] = case.value
    elif isinstance(parent[key], list):
        parent[key].append(case.value)
    else:
        parent[key] = case.value
    if ref is not None:
        data = json.dumps(document).encode()
        new = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        for entry in manifest["states"]:
            if entry["state"] == ref:
                entry["state"] = new
        (directory / "states" / f"{new['sha256']}.json").write_bytes(data)
    (directory / "recording.json").write_text(json.dumps(manifest), encoding="utf-8")


def _python_verdict(directory: Path) -> str | None:
    try:
        open_recording(directory).verify()
    except RecordingError as error:
        return str(error)
    except Exception as error:
        return f"untyped {type(error).__name__}: {error}"
    return None


def _js_verdicts(corpus: Path) -> dict[str, str | None]:
    assert _VP is not None
    subprocess.run(
        [_VP, "test", "run", "tests/recording-verdicts.test.ts"],
        cwd=_JS,
        env={**os.environ, "MARIMO_EXPORT_RECORDING_CORPUS": str(corpus)},
        check=True,
        capture_output=True,
        timeout=120,
    )
    return _load(corpus / "verdicts.json")


@pytest.mark.skipif(_VP is None, reason="requires the JavaScript workspace from make bootstrap")
@settings(
    max_examples=10,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
@given(cases=st.lists(_mutations(), min_size=1, max_size=60))
def test_python_and_js_readers_accept_the_same_recordings(cases: list[Mutation]) -> None:
    with tempfile.TemporaryDirectory() as temporary:
        corpus = Path(temporary)
        for index, case in enumerate(cases):
            _write(case, corpus / f"case-{index}")
        verdicts = _js_verdicts(corpus)
        disagreements = []
        for index, case in enumerate(cases):
            python = _python_verdict(corpus / f"case-{index}")
            js = verdicts[f"case-{index}"]
            if (python is None) != (js is None) or (python or "").startswith("untyped"):
                value = repr(case.value)[:80]
                disagreements.append(
                    (case.fixture, case.state, case.path, case.operation, value, python, js)
                )
        assert not disagreements


@pytest.mark.skipif(_VP is None, reason="requires the JavaScript workspace from make bootstrap")
def test_python_and_js_readers_judge_read_answer_fields_alike(tmp_path: Path) -> None:
    cases = (*_READ_FIELDS, *_VALID_READ_FIELDS)
    for index, case in enumerate(cases):
        _write(case, tmp_path / f"case-{index}")

    verdicts = _js_verdicts(tmp_path)

    judged = [
        (_python_verdict(tmp_path / f"case-{index}") is None, verdicts[f"case-{index}"] is None)
        for index in range(len(cases))
    ]
    assert judged == [(False, False)] * len(_READ_FIELDS) + [(True, True)] * len(_VALID_READ_FIELDS)
