import json
import subprocess
import sys
from pathlib import Path

from marimo_export.recording import open_recording

ROOT = Path(__file__).parents[3]
EXAMPLE = ROOT / "examples" / "quickstart"
QUICKSTART = ROOT / "docs" / "guide" / "getting-started.md"
PYPI_README = ROOT / "packages" / "python" / "README.md"


def _documented_source(document_path: Path, name: str, language: str) -> str:
    document = document_path.read_text(encoding="utf-8")
    opening = f"<!-- quickstart-source: {name} -->\n\n```{language}\n"
    return document.split(opening, 1)[1].split("\n```", 1)[0] + "\n"


def test_quickstart_sources_match_the_documented_files() -> None:
    for document in (QUICKSTART, PYPI_README):
        assert _documented_source(document, "report.py", "python") == (
            EXAMPLE / "report.py"
        ).read_text(encoding="utf-8")
        assert _documented_source(document, "report.plan.yaml", "yaml") == (
            EXAMPLE / "report.plan.yaml"
        ).read_text(encoding="utf-8")


def test_quickstart_records_two_report_windows(tmp_path: Path) -> None:
    target = tmp_path / "recording"
    subprocess.run(
        [
            str(
                Path(sys.executable).with_name(
                    "marimo-export.exe" if sys.platform == "win32" else "marimo-export"
                )
            ),
            "record",
            str(EXAMPLE / "report.py"),
            "--plan",
            str(EXAMPLE / "report.plan.yaml"),
            "--output",
            str(target),
        ],
        check=True,
        timeout=120,
    )
    recording = open_recording(target)
    recording.verify()
    for name, days in (("weekly", 7), ("monthly", 30)):
        state = recording.resolve({"days": days})
        assert state == recording.state(name)
        assert json.loads(recording.media(state.reads["summary"].media)) == {
            "days": days,
            "label": f"Last {days} days",
        }
        assert f"Last {days} days" in recording.media(state.reads["report"].media).decode()
