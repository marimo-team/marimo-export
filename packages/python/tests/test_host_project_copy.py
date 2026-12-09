from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import venv
from pathlib import Path

import pytest
from marimo_export.host import CopyLimitError, measure_copy
from marimo_export.host._copy import copy_notebook


def test_preflight_and_copy_charge_the_same_project_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    included = {
        "report.py": b"abc",
        "views/site.css": b"ab",
        "other/views/cache.json": b"c",
        "views/draft.md": b"",
    }
    ignored = {
        "views/.artifacts/render": b"x",
        ".locks/owner": b"x",
        "views/cache.json": b"x",
        "views/deep/cache.json": b"x",
        "results/old.tmp": b"x",
        ".owners": b"x",
        "draft.md": b"x",
        "tooling/conda-meta/packages": b"x",
        ".venv/pyvenv.cfg": b"x",
    }
    for name, content in (included | ignored).items():
        path = project / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(content)
    monkeypatch.setattr("marimo_export.host._copy._clone", lambda source, target: False)
    patterns = (".artifacts", ".locks", ".owners", "views/**/cache.json", "*.tmp", "./draft.md")
    assert measure_copy(project, exclude=patterns, limit=6) == 6
    assert measure_copy(project / "report.py", exclude=patterns) == 6
    assert not (project / "__marimo__").exists()
    with pytest.raises(CopyLimitError) as refused:
        measure_copy(project, exclude=patterns, limit=5)
    assert (refused.value.path, refused.value.size, refused.value.limit) == (project, 6, 5)
    with pytest.raises(CopyLimitError):
        copy_notebook(project, tmp_path / "too-large", copy_limit=5, exclude=patterns)
    copied = copy_notebook(project, tmp_path / "copy", copy_limit=6, exclude=patterns)
    for name, content in included.items():
        assert (copied / name).read_bytes() == content
    assert (copied / "tooling").samefile(project / "tooling")
    assert (copied / ".venv").samefile(project / ".venv")
    for path in (
        "views/.artifacts",
        ".locks",
        ".owners",
        "views/cache.json",
        "views/deep/cache.json",
        "results/old.tmp",
        "draft.md",
    ):
        assert not (copied / path).exists()


def test_preflight_charges_zero_for_files_the_temp_filesystem_can_clone(tmp_path: Path) -> None:
    from marimo_export.host._copy import _clone

    source = tmp_path / "project"
    source.mkdir()
    data = source / "data.bin"
    data.write_bytes(b"12345")
    with tempfile.TemporaryDirectory() as scratch:
        if not _clone(data, Path(scratch) / "probe"):
            pytest.skip("The host temporary filesystem requires full file copies.")
    assert measure_copy(source, limit=0) == 0


@pytest.mark.skipif(os.name != "posix", reason="Author-created POSIX links")
def test_copy_keeps_external_links_and_rebases_internal_links(tmp_path: Path) -> None:
    external = tmp_path / "shared"
    external.mkdir()
    data = external / "rows.csv"
    data.write_text("initial")
    project = tmp_path / "project"
    project.mkdir()
    (project / "a").symlink_to("../shared", target_is_directory=True)
    (project / "b").symlink_to(data)
    (project / "local.txt").write_text("author")
    (project / "local").symlink_to(project / "local.txt")
    copied = copy_notebook(project, tmp_path / "private")
    assert (copied / "a").is_symlink()
    assert (copied / "b").is_symlink()
    assert (copied / "a" / "rows.csv").samefile(data)
    (copied / "b").write_text("updated")
    (copied / "local").write_text("private")
    assert data.read_text() == "updated"
    assert (project / "local.txt").read_text() == "author"
    assert (copied / "local.txt").read_text() == "private"


@pytest.mark.skipif(os.name != "posix", reason="Author-created POSIX links")
def test_link_parent_traversal_and_dangling_targets_survive_copy(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    data = tmp_path / "shared" / "inputs"
    data.mkdir(parents=True)
    (project / "data").symlink_to(data)
    (project / "report").symlink_to("data/../latest")
    (project / "aliased-data").symlink_to("data")
    private = copy_notebook(project, tmp_path / "copy")
    assert (private / "report").is_symlink()
    assert not (private / "report").exists()
    (data.parent / "latest").write_text("new")
    assert (private / "report").read_text() == "new"
    assert (private / "aliased-data").samefile(data)


def test_uv_run_in_private_project_uses_author_environment(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "pyproject.toml").write_text(
        '[project]\nname = "analysis"\nversion = "0.0.1"\nrequires-python = ">=3.10"\n'
    )
    environment = project / ".venv"
    venv.EnvBuilder(with_pip=False).create(environment)
    (environment / "author-marker").write_text("shared environment")
    private = copy_notebook(project, tmp_path / "copy")
    result = subprocess.run(
        [
            "uv",
            "run",
            "--offline",
            "--no-sync",
            "python",
            "-c",
            "from pathlib import Path; import sys; "
            "print((Path(sys.prefix) / 'author-marker').read_text())",
        ],
        cwd=private,
        env={
            key: value
            for key, value in os.environ.items()
            if key not in {"VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"}
        },
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    shutil.rmtree(private)
    assert result.stdout.strip() == "shared environment"
    assert (environment / "author-marker").exists()


@pytest.mark.parametrize("pattern", ["", "/name", "../data", "within/../data", r"C:\data"])
def test_measure_copy_requires_project_relative_patterns(tmp_path: Path, pattern: str) -> None:
    with pytest.raises(ValueError, match="project-relative"):
        measure_copy(tmp_path, exclude=(pattern,))


def test_excluded_file_argument_fails_preflight_and_copy(tmp_path: Path) -> None:
    notebook = tmp_path / "report.py"
    notebook.touch()
    with pytest.raises(ValueError, match=r"report\.py.*excluded"):
        measure_copy(notebook, exclude=("*.py",))
    with pytest.raises(ValueError, match=r"report\.py.*excluded"):
        copy_notebook(notebook, tmp_path / "private", exclude=("*.py",))
