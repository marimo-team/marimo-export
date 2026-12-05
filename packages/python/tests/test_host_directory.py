from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from host_inputs import initial_values
from marimo_export import StateSpace
from marimo_export.delivery import DeliveryError
from marimo_export.host import HostError, open_host
from marimo_export.host.marimo import MarimoLauncher
from marimo_export.recorder import record
from marimo_export.recorder._states import drive_states

_MARIMO = (sys.executable, "-m", "marimo")
_NOTEBOOK = """import marimo
app = marimo.App()

@app.cell
def _():
    import marimo as mo
    slider = mo.ui.slider(1, 10, value=4)
    slider
    return (slider,)

@app.cell
def _():
    total = 42
    return (total,)
"""


@pytest.mark.application
@pytest.mark.asyncio
@pytest.mark.parametrize("copy", [False, True], ids=["in-place", "private"])
async def test_project_host_lists_and_runs_root_and_nested_notebooks(
    tmp_path: Path, copy: bool
) -> None:
    project = tmp_path / "research"
    nested = project / "reports"
    nested.mkdir(parents=True)
    notebooks = (project / "analysis.py", nested / "analysis.py")
    for notebook in notebooks:
        notebook.write_text(_NOTEBOOK, encoding="utf-8")
    (project / "helper.py").write_text("total = 17", encoding="utf-8")
    exclude = ()
    if copy:
        draft = project / "draft.py"
        draft.write_text(_NOTEBOOK, encoding="utf-8")
        exclude = ("draft.py",)
    async with open_host(project, launcher=MarimoLauncher(_MARIMO), copy=copy, exclude=exclude) as (
        host,
        ids,
    ):
        assert len(ids) == 2
        selected = [await host.resolve(book) for book in notebooks]
        assert set(selected) == set(ids)
        for book in ids:
            assert host.owns(book) is copy
            await host.start(book)
            run = await host.run_cells(book)
            assert run["state"]["outcome"]["kind"] == "succeeded"
            assert await initial_values(host, book, ("slider",)) == {"slider": 4}
        if copy:
            assert selected[0] is not None
            with pytest.raises(DeliveryError, match="contains its source notebook"):
                await record(host, selected[0], nested, replace=True)
            catalog = await host.snapshot(kinds=("project",))
            root = next(
                Path(event.data["project"]["root"]) for event in catalog if event.kind == "project"
            )
            assert root != project
            assert (root / "reports" / "__marimo__" / "cache").samefile(
                nested / "__marimo__" / "cache"
            )
    assert all(not host.owns(book) for book in ids)


@pytest.mark.asyncio
async def test_empty_project_host_yields_ready_catalog(tmp_path: Path) -> None:
    async with open_host(tmp_path, launcher=MarimoLauncher(_MARIMO), copy=False) as (host, ids):
        assert ids == ()
        assert "notebook.create" in await host.operations()


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "posix", reason="requires file symlinks")
async def test_rebinding_a_private_notebook_to_an_author_file_forbids_ordinary_edits(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    source = project / "report.py"
    source.write_text(_NOTEBOOK, encoding="utf-8")
    async with open_host(project, launcher=MarimoLauncher(_MARIMO)) as (host, (book,)):
        snapshot = await host.snapshot(kinds=("project",))
        private = next(
            Path(event.data["project"]["root"]) for event in snapshot if event.kind == "project"
        )
        member = private / "report.py"
        await host.start(book)
        await host.run_cells(book)
        states = StateSpace(default_state="other", states={"other": {"total": 3}})
        async with drive_states(host, book, states, ordinary=("total",)) as driver:
            member.unlink()
            member.symlink_to(source)
            assert not host.owns(book)
            with pytest.raises(HostError, match="owned notebook copy"):
                await driver.move({"total": 3})
        assert source.read_text(encoding="utf-8") == _NOTEBOOK


@pytest.mark.application
@pytest.mark.asyncio
@pytest.mark.parametrize("cache_prefix", [False, True], ids=["adjacent", "prefix"])
async def test_private_project_caches_are_fresh_on_each_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cache_prefix: bool
) -> None:
    project = tmp_path / "research"
    nested = project / "reports"
    nested.mkdir(parents=True)
    author_entries = []
    for folder in (project, nested):
        (folder / "analysis.py").write_text(_NOTEBOOK, encoding="utf-8")
        author_cache = folder / "__marimo__" / "cache"
        author_cache.mkdir(parents=True)
        entry = author_cache / "author-entry"
        entry.write_text("warm cache", encoding="utf-8")
        author_entries.append(entry)
    shared_prefix = tmp_path / "shared-prefix"
    if cache_prefix:
        monkeypatch.setenv("PYTHONPYCACHEPREFIX", str(shared_prefix))
    else:
        monkeypatch.delenv("PYTHONPYCACHEPREFIX", raising=False)

    private_roots = []
    for launch in range(2):
        async with open_host(
            project, launcher=MarimoLauncher(_MARIMO, cache_cells=True), share_cache=False
        ) as (
            host,
            ids,
        ):
            catalog = await host.snapshot(kinds=("project",))
            root = next(
                Path(event.data["project"]["root"]) for event in catalog if event.kind == "project"
            )
            private_roots.append(root)
            cache_folders = list(root.parent.glob("**/__marimo__/cache"))
            assert all(not list(cache.iterdir()) for cache in cache_folders)
            assert len(ids) == 2
            for book in ids:
                assert host.owns(book)
                await host.start(book)
                run = await host.run_cells(book)
                assert run["state"]["outcome"]["kind"] == "succeeded"
            caches = list(root.parent.glob("**/__marimo__/cache"))
            assert {cache.parent.parent.name for cache in caches} == {"research", "reports"}
            assert all(list(cache.iterdir()) for cache in caches)
            marker = next(cache for cache in caches if cache.parent.parent.name == "reports")
            (marker / "reader-entry").write_text(f"launch {launch}", encoding="utf-8")
        assert not root.parent.exists()
    assert private_roots[0] != private_roots[1]
    for entry in author_entries:
        assert list(entry.parent.iterdir()) == [entry]
        assert entry.read_text(encoding="utf-8") == "warm cache"
    assert not shared_prefix.exists()


@pytest.mark.application
@pytest.mark.asyncio
@pytest.mark.parametrize("relative_prefix", [False, True], ids=["absolute", "relative"])
async def test_copied_project_reuses_author_caches_under_bytecode_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative_prefix: bool
) -> None:
    project = tmp_path / "research"
    nested = project / "reports"
    nested.mkdir(parents=True)
    prefix = tmp_path / "author-cache"
    monkeypatch.setenv("PYTHONPYCACHEPREFIX", "../author-cache" if relative_prefix else str(prefix))
    counters = []
    for folder in (project, nested):
        counter = tmp_path / f"{folder.name}.runs"
        counters.append(counter)
        source = _NOTEBOOK.replace(
            "    total = 42",
            "    from pathlib import Path as _Path\n"
            f"    with _Path({str(counter)!r}).open('a') as _counter:\n"
            "        _counter.write('run')\n"
            "    total = 42",
        )
        (folder / "analysis.py").write_text(source, encoding="utf-8")

    author_output: set[Path] | None = None
    for copy in (False, True, True):
        async with open_host(
            project, launcher=MarimoLauncher(_MARIMO, cache_cells=True), copy=copy
        ) as (host, ids):
            assert len(ids) == 2
            for book in ids:
                await host.start(book)
                run = await host.run_cells(book)
                assert run["state"]["outcome"]["kind"] == "succeeded"
        assert [counter.read_text(encoding="utf-8") for counter in counters] == ["run", "run"]
        if not copy:
            author_output = {
                path.relative_to(prefix) for path in prefix.glob("**/__marimo__/cache")
            }
            assert {path.parent.parent.name for path in author_output} == {"research", "reports"}
        else:
            assert {path.relative_to(prefix) for path in prefix.glob("**/__marimo__/cache")} == (
                author_output
            )
