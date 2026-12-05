from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from marimo_export.recording import RecordingError, RecordingLimits, SourceInfo, open_recording

_PROTOCOL = Path(__file__).resolve().parents[3] / "protocols" / "recording"
_REPORT = _PROTOCOL / "fixtures" / "report"
_CASES = json.loads((_PROTOCOL / "cases.json").read_bytes())


@pytest.fixture
def report(tmp_path: Path) -> Path:
    return Path(shutil.copytree(_REPORT, tmp_path / "report"))


def _mutate(report: Path, case: dict[str, Any]) -> None:
    manifest_path = report / "recording.json"
    manifest = json.loads(manifest_path.read_bytes())
    ref = manifest["states"][0]["state"]
    target = manifest
    if case["target"] == "state":
        target = json.loads((report / "states" / (ref["sha256"] + ".json")).read_bytes())
    node = target
    for key in case["path"][:-1]:
        node = node[key]
    node[case["path"][-1]] = case["value"]
    if case["target"] == "state":
        data = json.dumps(target).encode()
        ref.update(sha256=hashlib.sha256(data).hexdigest(), size=len(data))
        (report / "states" / (ref["sha256"] + ".json")).write_bytes(data)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def test_select_states_and_read_captured_media() -> None:
    recording = open_recording(_REPORT)
    assert recording.default_state == "weekly"
    assert recording.inputs == {"days": "control"}
    assert recording.outputs == ("c2",)
    assert recording.provenance.notebook_id == "n1"
    assert [event.kind for event in recording.catalog][-1] == "ready"
    assert [(entry.names, entry.inputs) for entry in recording.states] == [
        (("weekly", "default-week"), {"days": 7}),
        (("fortnight",), {"days": 14}),
    ]
    weekly = recording.state()
    assert weekly.names == ("weekly", "default-week")
    assert recording.state("default-week").inputs == weekly.inputs == {"days": 7}
    assert weekly.read_names == ("total",)
    total = weekly.read("total")
    assert (total.mimetype, total.size, total.bytes, total.json()) == (
        "application/json",
        2,
        b"42",
        42,
    )
    meta = weekly.read_meta("total")
    assert meta is not None
    assert (meta.variable, meta.pointer, meta.media.size) == ("summary", "/total", 2)
    assert recording.state({"days": 14}).read("total").text() == "84"
    assert weekly.file_paths == ("public/trend.svg",)
    trend = weekly.file("public/trend.svg")
    assert (trend.mimetype, trend.width, trend.height) == ("image/svg+xml", 80, 24)
    assert weekly.file_meta("public/trend.svg") == weekly.file_meta("public/trend.svg")
    assert weekly.extensions() == ("org.example.report",)
    report = weekly.extension("org.example.report")
    assert report is not None and isinstance(report.data, Mapping)
    assert report.data["title"] == "7-day report"
    assert report.media_names == ("preview",)
    assert report.media("preview").bytes == trend.bytes
    assert weekly.extension("org.example.missing") is None
    assert recording.extensions() == ()
    snapshot = weekly.snapshot()
    assert any(event.kind == "cell" for event in snapshot.events)
    recording.verify()


def test_state_selection_requires_an_existing_alias_or_complete_vector() -> None:
    recording = open_recording(_REPORT)
    for selection in ("month", {}, {"days": 8}):
        with pytest.raises(RecordingError) as missing:
            recording.state(selection)
        assert missing.value.code == "not_found"
    state = recording.state()
    for read in (state.read, state.file):
        with pytest.raises(RecordingError) as absent:
            read("absent")
        assert absent.value.code == "not_found"
    assert state.read_meta("absent") is None
    assert state.read_problem("total") is None


def test_state_values_are_detached_from_reader_selection() -> None:
    recording = open_recording(_REPORT)
    inputs = recording.state().inputs
    with pytest.raises(TypeError):
        inputs["days"] = 8  # ty: ignore[invalid-assignment]  # pyrefly: ignore[unsupported-operation]
    assert recording.state({"days": 7}).names == ("weekly", "default-week")


@pytest.mark.parametrize("case", _CASES["cases"], ids=lambda case: case["name"])
def test_invalid_recording(report: Path, case: dict[str, Any]) -> None:
    _mutate(report, case)
    with pytest.raises(RecordingError):
        open_recording(report).verify()


@pytest.mark.parametrize("case", _CASES["valid"], ids=lambda case: case["name"])
def test_accepted_recording(report: Path, case: dict[str, Any]) -> None:
    _mutate(report, case)
    open_recording(report).verify()


def test_verify_checks_every_vector_referencing_the_same_state(report: Path) -> None:
    manifest_path = report / "recording.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["states"][1]["state"] = manifest["states"][0]["state"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    recording = open_recording(report)
    assert recording.state("weekly").read("total").bytes == b"42"
    with pytest.raises(RecordingError, match="control 'days' disagrees"):
        recording.verify()
    with pytest.raises(RecordingError):
        recording.state({"days": 14})


def test_state_read_checks_original_document_bytes(report: Path) -> None:
    recording = open_recording(report)
    digest = json.loads((report / "recording.json").read_bytes())["states"][0]["state"]["sha256"]
    state_file = report / "states" / f"{digest}.json"
    state_file.write_bytes(state_file.read_bytes().replace(b"7-day report", b"8-day report"))
    with pytest.raises(RecordingError, match="SHA-256"):
        recording.state("weekly")


def test_verify_includes_manifest_extension_media(report: Path) -> None:
    _mutate(
        report,
        {
            "target": "manifest",
            "path": ["extensions"],
            "value": {
                "org.example.poster": {
                    "data": {"version": 1},
                    "media": {"cover": {"sha256": "a" * 64, "size": 0, "mimetype": "image/png"}},
                }
            },
        },
    )
    recording = open_recording(report)
    assert recording.state().read("total").bytes == b"42"
    poster = recording.extension("org.example.poster")
    assert poster is not None and poster.media_meta("cover") is not None
    with pytest.raises(RecordingError, match="media/"):
        recording.verify()


def test_read_rejects_media_with_changed_content(report: Path) -> None:
    recording = open_recording(report)
    state = recording.state("weekly")
    digest = hashlib.sha256(state.read("total").bytes).hexdigest()
    (report / "media" / digest).write_bytes(b"43")
    with pytest.raises(RecordingError, match="SHA-256") as changed:
        state.read("total")
    assert changed.value.code == "integrity"
    with pytest.raises(RecordingError, match="SHA-256"):
        recording.verify()


def test_manifest_rejects_duplicate_keys(report: Path) -> None:
    manifest_path = report / "recording.json"
    manifest_path.write_bytes(
        manifest_path.read_bytes().replace(b'"version":1', b'"version":1,"version":1')
    )
    with pytest.raises(RecordingError, match="duplicate"):
        open_recording(report)


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX symlinks")
def test_state_read_refuses_symlinked_member_directory(report: Path) -> None:
    recording = open_recording(report)
    paths = report / "states"
    moved = report.parent / "external-states"
    paths.rename(moved)
    paths.symlink_to(moved, target_is_directory=True)
    with pytest.raises(RecordingError):
        recording.state("weekly")


def test_empty_output_selection_keeps_structural_events_and_named_reads() -> None:
    recording = open_recording(_PROTOCOL / "fixtures" / "values-only")
    assert recording.outputs == ()
    state = recording.state()
    events = state.snapshot().events
    assert any(event.kind == "cell" for event in events)
    assert all(event.kind not in {"output", "console"} for event in events)
    assert state.read("total").bytes == b"42"
    recording.verify()


def test_reader_applies_manifest_and_member_limits_at_read_time() -> None:
    with pytest.raises(RecordingError):
        open_recording(_REPORT, limits=RecordingLimits(manifest_bytes=0))
    small = open_recording(_REPORT, limits=RecordingLimits(member_bytes=2))
    with pytest.raises(RecordingError) as limited:
        small.state("weekly")
    assert limited.value.code == "limit_exceeded"
    document = max(p.stat().st_size for p in (_REPORT / "states").iterdir())
    fitting = open_recording(_REPORT, limits=RecordingLimits(member_bytes=document))
    assert fitting.state("weekly").read("total").bytes == b"42"


def test_total_byte_limit_counts_each_referenced_file_once() -> None:
    total = sum(
        p.stat().st_size for folder in ("states", "media") for p in (_REPORT / folder).iterdir()
    )
    open_recording(_REPORT, limits=RecordingLimits(total_bytes=total)).verify()
    with pytest.raises(RecordingError):
        open_recording(_REPORT, limits=RecordingLimits(total_bytes=total - 1)).verify()


def test_media_reference_size_can_exceed_the_default_read_limit(report: Path) -> None:
    size = (64 << 20) + 1
    _mutate(report, {"target": "state", "path": ["reads", "total", "media", "size"], "value": size})
    recording = open_recording(report)
    meta = recording.state().read_meta("total")
    assert meta is not None and meta.media.size == size
    with pytest.raises(RecordingError, match="byte read limit"):
        recording.state().read("total")
    with pytest.raises(RecordingError, match="file size"):
        open_recording(report, limits=RecordingLimits(member_bytes=size)).state().read("total")


_VALUES_ONLY = _PROTOCOL / "fixtures" / "values-only"
_DOUBLED = SourceInfo("python", "7fca1b25d7b12e9b3181993608da506c34e00b556bbcd1c7502787c310278741")
_RULES = SourceInfo("python", "cdc5e90208640a6a348ffa8428d8cdf5dba2b542972ee49e4e28b3a2dee21add")


def test_read_meta_names_the_accepted_entry_and_the_transform() -> None:
    state = open_recording(_VALUES_ONLY).state()
    total, doubled, display = (state.read_meta(name) for name in ("total", "doubled", "display"))
    assert total is not None and doubled is not None and display is not None
    assert (total.accept, total.accepted, total.transform) == (
        ("application/json",),
        "application/json",
        None,
    )
    assert (doubled.accepted, doubled.transform) == ("application/json", _DOUBLED)
    assert (display.accept, display.accepted, display.media.mimetype) == ((), "*/*", "text/plain")
    missing = state.read_problem("missing")
    assert missing is not None
    assert (missing.accept, missing.transform) == (("application/json", "text/plain"), None)


def test_provenance_lists_the_session_rules_in_order() -> None:
    assert open_recording(_VALUES_ONLY).provenance.rules == (_RULES,)
    assert open_recording(_REPORT).provenance.rules == ()


@pytest.mark.parametrize("case", _CASES["replay"], ids=lambda case: case["name"])
def test_replay_by_media_preference(case: dict[str, Any]) -> None:
    state = open_recording(_VALUES_ONLY).state()
    if case["answer"] == "media":
        assert state.read(case["read"], accept=case["accept"]).bytes
        return
    with pytest.raises(RecordingError) as refused:
        state.read(case["read"], accept=case["accept"])
    assert refused.value.code.replace("_", "-") == case["answer"]
    assert refused.value.available == tuple(case["available"])
    if case["answer"] == "not-acceptable":
        assert refused.value.problem is not None and refused.value.problem.status == 406
