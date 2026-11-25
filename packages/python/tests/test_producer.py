from __future__ import annotations

from pathlib import Path

import pytest
from export_integration_support import NOTEBOOK_TIMEOUT
from marimo_export import ExportSpec, OutputSpec
from marimo_export.errors import ExecutionError, SessionError
from marimo_export.producer import open_notebook
from marimo_export.repository import ExportRepository

_CELLS = """\
import marimo

app = marimo.App()


@app.cell
def _():
    answer = 42
    return (answer,)


if __name__ == "__main__":
    app.run()
"""


def _write_notebook(path: Path, counter: Path) -> None:
    path.write_text(
        f"""\
import marimo

app = marimo.App()


@app.cell
def _():
    from pathlib import Path
    counter = Path({str(counter)!r})
    runs = int(counter.read_text()) + 1 if counter.exists() else 1
    counter.write_text(str(runs))
    answer = 42
    return (answer,)


if __name__ == "__main__":
    app.run()
""",
        encoding="utf-8",
    )


def _spec() -> ExportSpec:
    return ExportSpec(
        default_state="baseline",
        states={"baseline": {}},
        outputs={"answer": OutputSpec.json("answer")},
    )


def test_owned_notebook_detects_source_change_before_next_operation(tmp_path: Path) -> None:
    notebook = tmp_path / "notebook.py"
    counter = tmp_path / "autoruns.txt"
    _write_notebook(notebook, counter)

    with open_notebook(notebook, timeout=NOTEBOOK_TIMEOUT) as producer:
        notebook.write_text(
            notebook.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8"
        )
        with pytest.raises(ExecutionError, match="source changed"):
            producer._plan(_spec())


def test_owned_notebook_context_is_single_use(tmp_path: Path) -> None:
    notebook = tmp_path / "notebook.py"
    _write_notebook(notebook, tmp_path / "autoruns.txt")
    producer = open_notebook(notebook, timeout=NOTEBOOK_TIMEOUT)

    with producer:
        pass
    with pytest.raises(SessionError, match="single use"), producer:
        pass


def test_session_capture_returns_prepared_export_and_borrows_the_session(tmp_path: Path) -> None:
    notebook = tmp_path / "notebook.py"
    counter = tmp_path / "autoruns.txt"
    _write_notebook(notebook, counter)
    repository = ExportRepository.open(tmp_path / "repository")
    try:
        with open_notebook(notebook, timeout=NOTEBOOK_TIMEOUT) as producer:
            session = producer._require_open()
            plan = session.plan(spec=_spec(), repository=repository)
            assert plan.missing_states == plan.state_fingerprints
            assert counter.read_text(encoding="utf-8") == "1"
            prepared = session.capture(spec=_spec(), repository=repository)
            try:
                assert prepared.open().notebook.filename == "notebook.py"
                assert prepared.open().default_state.output("answer").json() == 42
                assert session.inspect().filename == "notebook.py"
            finally:
                prepared.close()
    finally:
        repository.close()

    assert counter.read_text(encoding="utf-8") == "1"


@pytest.mark.parametrize(
    "header",
    [
        "# /// script\n# dependencies = [\n# ///\n",
        "# /// script\n# tool = 1\n# ///\n",
        "# /// script\n# x = 1\n# ///\n# /// script\n# y = 1\n# ///\n",
    ],
    ids=["invalid-toml", "tool-not-a-table", "two-blocks"],
)
def test_owned_notebook_rejects_unusable_script_metadata(tmp_path: Path, header: str) -> None:
    notebook = tmp_path / "notebook.py"
    notebook.write_text(header + _CELLS, encoding="utf-8")

    with pytest.raises(ExecutionError) as raised, open_notebook(notebook):
        pytest.fail("the invalid notebook was admitted")

    assert raised.value.code == "notebook_invalid"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["notebook.py"]
