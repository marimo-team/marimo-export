from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest
from marimo_export.recording import RecordingError, open_recording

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
    assert recording.default_state == recording.state("default-week")
    assert recording.media(recording.state("weekly").reads["total"].media) == b"42"
    assert recording.media(recording.resolve({"days": 14}).reads["total"].media) == b"84"
    assert recording.default_state.extensions["org.example.report"].data["title"] == "7-day report"
    recording.verify()


def test_state_selection_requires_an_existing_alias_or_complete_vector() -> None:
    recording = open_recording(_REPORT)
    with pytest.raises(KeyError):
        recording.state("month")
    with pytest.raises(KeyError):
        recording.resolve({})
    with pytest.raises(KeyError):
        recording.resolve({"days": 8})


def test_manifest_is_detached_from_reader_selection() -> None:
    recording = open_recording(_REPORT)
    recording.manifest.states[0].inputs["days"] = 8
    assert recording.resolve({"days": 7}) == recording.default_state
    assert recording.manifest.states[0].inputs == {"days": 7}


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
    assert recording.media(recording.state("weekly").reads["total"].media) == b"42"
    with pytest.raises(RecordingError, match="control 'days' disagrees"):
        recording.verify()
    with pytest.raises(RecordingError):
        recording.resolve({"days": 14})


def test_state_read_checks_original_document_bytes(report: Path) -> None:
    recording = open_recording(report)
    digest = recording.manifest.states[0].state.sha256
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
    assert recording.media(recording.default_state.reads["total"].media) == b"42"
    with pytest.raises(RecordingError, match="media/"):
        recording.verify()


def test_read_rejects_media_with_changed_content(report: Path) -> None:
    recording = open_recording(report)
    media = recording.state("weekly").reads["total"].media
    (report / "media" / media.sha256).write_bytes(b"43")
    with pytest.raises(RecordingError, match="SHA-256"):
        recording.media(media)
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
