from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import suppress
from datetime import datetime, timezone
from itertools import count
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest
from marimo_export.host import (
    CopyLimitError,
    HostClient,
    HostError,
    MarimoLauncher,
    ValueMedia,
    discover_hosts,
    open_host,
)
from marimo_export.host._copy import _clone, copy_notebook
from marimo_export.host._managed import _PROCESS_OWNER, _stop
from marimo_export.host.experimental import require_driver, resolve_drivers


def test_discovery_reads_private_live_loopback_records(tmp_path: Path) -> None:
    now = datetime.fromtimestamp(psutil.Process().create_time(), tz=timezone.utc)
    record = dict(
        version=1,
        process={"pid": os.getpid(), "started_at": now.isoformat()},
        name="author",
        url="http://127.0.0.1:5172/api/marimo/v1",
        token="local-bearer",
    )

    def write(name: str, **overrides: object) -> Path:
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps({**record, **overrides}), encoding="utf-8")
        path.chmod(0o600)
        return path

    tmp_path.chmod(0o700)
    write("one")
    write("unsupported", version=2)
    write("remote", url="https://remote.example/api/marimo/v1")
    write("stale", process={"pid": os.getpid(), "started_at": "2000-01-01T12:00:00Z"})
    if os.name == "posix":
        write("public").chmod(0o644)
        (tmp_path / "linked.json").symlink_to(tmp_path / "one.json")
    found = discover_hosts(directory=tmp_path)
    assert [host.id for host in found] == ["one"]
    assert found[0].url == record["url"]
    assert found[0].token == record["token"]
    assert found[0].token not in repr(found[0])
    if os.name == "posix":
        tmp_path.chmod(0o755)
        assert discover_hosts(directory=tmp_path) == ()


def _publish_record(directory: Path) -> None:
    directory.mkdir(mode=0o700, parents=True)
    started = datetime.fromtimestamp(psutil.Process().create_time(), tz=timezone.utc)
    path = directory / "live.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "process": {"pid": os.getpid(), "started_at": started.isoformat()},
                "name": "author",
                "url": "http://127.0.0.1:5172/api/marimo/v1",
                "token": "local-bearer",
            }
        ),
        encoding="utf-8",
    )
    path.chmod(0o600)


@pytest.mark.skipif(os.name != "posix", reason="XDG state directories apply to POSIX hosts.")
@pytest.mark.parametrize(
    ("variables", "records"),
    [
        ({"XDG_STATE_HOME": "{root}/state", "HOME": "{root}/home"}, "state/marimo/hosts-v1"),
        ({"XDG_STATE_HOME": "  ", "HOME": "{root}/home"}, "home/.local/state/marimo/hosts-v1"),
        ({"HOME": "{root}/home"}, "home/.local/state/marimo/hosts-v1"),
    ],
)
def test_discovery_resolves_the_state_directory_from_the_given_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variables: dict[str, str], records: str
) -> None:
    environment = {name: value.format(root=tmp_path) for name, value in variables.items()}
    _publish_record(tmp_path / records)
    for name in ("XDG_STATE_HOME", "HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "elsewhere"))
    assert discover_hosts() == ()
    assert [record.id for record in discover_hosts(environment=environment)] == ["live"]
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    assert [record.id for record in discover_hosts()] == ["live"]


def test_discovery_takes_one_directory_source(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="either directory or environment"):
        discover_hosts(directory=tmp_path, environment={"HOME": str(tmp_path)})


def test_private_notebook_shares_computation_cache_and_owns_other_files(tmp_path: Path) -> None:
    source = tmp_path / "author"
    source.mkdir()
    notebook = source / "analysis.py"
    notebook.write_text("threshold = 2", encoding="utf-8")
    data = source / "weights"
    data.write_bytes(b"original")
    (source / "__marimo__" / "session").mkdir(parents=True)
    if os.name == "posix":
        (source / "alias").symlink_to(data)
    root = tmp_path / "temporary" / "author"
    root.parent.mkdir()
    copied = copy_notebook(notebook, root)
    assert copied.name == "analysis.py"
    copied.write_text("threshold = 5", encoding="utf-8")
    (root / ("alias" if os.name == "posix" else "weights")).write_bytes(b"private")
    assert (root / "weights").read_bytes() == b"private"
    assert notebook.read_text(encoding="utf-8") == "threshold = 2"
    assert data.read_bytes() == b"original"
    assert not (root / "__marimo__" / "session").exists()
    (root / "__marimo__" / "cache" / "entry").write_bytes(b"shared")
    shutil.rmtree(root)
    assert (source / "__marimo__" / "cache" / "entry").read_bytes() == b"shared"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("authored", "override", "expected"),
    [(True, None, "run"), (False, True, "run"), (True, False, "runrun")],
)
async def test_owned_hosts_apply_cell_cache_policy_to_private_copies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    authored: bool,
    override: bool | None,
    expected: str,
) -> None:
    monkeypatch.delenv("PYTHONPYCACHEPREFIX", raising=False)
    parent = tmp_path / "author"
    parent.mkdir()
    counter = tmp_path / "work"
    counter.touch()
    notebook = parent / "analysis.py"
    notebook.write_text(
        "# /// script\n"
        "# [tool.marimo.runtime]\n"
        f"# cache_cells = {str(authored).lower()}\n"
        "# ///\n"
        "import marimo\n"
        "app = marimo.App()\n"
        "@app.cell\n"
        "def _():\n"
        "    from pathlib import Path\n"
        f"    with Path({str(counter)!r}).open('a') as _file:\n"
        "        _file.write('run')\n"
        "    Path('private.txt').write_text('owned folder')\n"
        "    score = 42\n"
        "    return (score,)\n"
        "if __name__ == '__main__':\n"
        "    app.run()\n",
        encoding="utf-8",
    )
    for _ in range(2):
        async with open_host(
            notebook,
            launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=override),
        ) as (
            host,
            (notebook_id,),
        ):
            assert await host.resolve(notebook) == notebook_id
            await host.start(notebook_id)
            run = await host.run_cells(notebook_id)
            assert run["state"]["outcome"]["kind"] == "succeeded"
        assert not (parent / "private.txt").exists()
        assert all(record.url != host.api_url for record in discover_hosts())
    assert counter.read_text(encoding="utf-8") == expected


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.name != "posix" or os.geteuid() == 0, reason="POSIX directory modes bind a non-root user."
)
@pytest.mark.parametrize(
    ("notebook", "served", "read_only", "prefix"),
    [
        ("analysis.py", "analysis.py", ".", None),
        ("analysis.py", "analysis.py", ".", "pycache"),
        ("views/analysis.py", ".", "views", None),
    ],
    ids=["notebook-folder", "relative-pycache-prefix", "nested-notebook-folder"],
)
async def test_read_only_project_records_with_a_private_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    notebook: str,
    served: str,
    read_only: str,
    prefix: str | None,
) -> None:
    if prefix is None:
        monkeypatch.delenv("PYTHONPYCACHEPREFIX", raising=False)
    else:
        monkeypatch.setenv("PYTHONPYCACHEPREFIX", prefix)
    scratch = tmp_path / "temporary"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    project = tmp_path / "author"
    (project / notebook).parent.mkdir(parents=True)
    (project / notebook).write_text(
        "import marimo\napp = marimo.App()\n@app.cell\ndef _():\n"
        "    score = 42\n    return (score,)\n",
        encoding="utf-8",
    )
    locked = project / read_only
    authored = sorted(locked.rglob("*"))
    locked.chmod(0o555)
    try:
        async with open_host(
            project / served,
            launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=True),
        ) as (host, _):
            notebook_id = await host.resolve(project / notebook)
            assert notebook_id is not None
            await host.start(notebook_id)
            run = await host.run_cells(notebook_id)
            assert run["state"]["outcome"]["kind"] == "succeeded"
    finally:
        locked.chmod(0o755)
    assert sorted(locked.rglob("*")) == authored
    assert list(scratch.iterdir()) == []


@pytest.mark.asyncio
async def test_unknown_launch_option_fails_before_launch(tmp_path: Path) -> None:
    notebook = tmp_path / "analysis.py"
    notebook.touch()
    with pytest.raises(TypeError):
        async with open_host(
            notebook,
            launcher=MarimoLauncher((sys.executable,)),
            share_cach=False,  # pyrefly: ignore[unexpected-keyword]
        ):
            pytest.fail("An unknown option cannot launch a host")


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "posix", reason="Author-created POSIX links")
async def test_linked_author_cache_directory_fails_before_launch(tmp_path: Path) -> None:
    project = tmp_path / "author"
    (project / "__marimo__").mkdir(parents=True)
    (tmp_path / "elsewhere").mkdir()
    (project / "__marimo__" / "cache").symlink_to(tmp_path / "elsewhere")
    notebook = project / "analysis.py"
    notebook.touch()
    with pytest.raises(ValueError, match="regular directory"):
        async with open_host(notebook, launcher=MarimoLauncher((sys.executable,))):
            pytest.fail("A linked cache directory cannot be shared")


@pytest.mark.asyncio
async def test_matplotlib_control_runs_again_after_a_cached_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PYTHONPYCACHEPREFIX", raising=False)
    source = tmp_path / "source"
    source.mkdir()
    counter = tmp_path / "figure-runs"
    notebook = source / "figure.py"
    notebook.write_text(
        f"""# /// script
# [tool.marimo.runtime]
# cache_cells = false
# ///
import marimo
app = marimo.App()

@app.cell
def _():
    import marimo as mo
    return (mo,)

@app.cell
def _():
    from pathlib import Path as _Path
    import matplotlib.pyplot as _plt
    figure, _axes = _plt.subplots()
    _axes.plot([1, 2, 3])
    with _Path({str(counter)!r}).open("a") as _marker:
        _marker.write("run")
    figure
    return (figure,)

@app.cell
def _(mo):
    color = mo.ui.slider(1, 3, value=2)
    color
    return (color,)
""",
        encoding="utf-8",
    )
    for override in (True, None):
        async with open_host(
            notebook,
            launcher=MarimoLauncher((sys.executable, "-m", "marimo"), cache_cells=override),
        ) as (host, (notebook_id,)):
            await host.start(notebook_id)
            await host.run_cells(notebook_id)
            inputs = require_driver(
                (await resolve_drivers(host, notebook_id)).inputs, "read controls"
            )
            state = await inputs.read_state(notebook_id, names=("color",))
            assert {name: control.initial for name, control in state.controls.items()} == {
                "color": 2
            }
    assert counter.read_text(encoding="utf-8") == "runrun"


@pytest.mark.asyncio
@pytest.mark.parametrize("record_directory", ["hosts-v1", "hosts-v2"])
async def test_owned_discovery_reports_only_its_process_version(
    tmp_path: Path, record_directory: str
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    notebook = project / "report.py"
    notebook.touch()
    state = tmp_path / "state"
    env = dict(os.environ)
    env.update(XDG_STATE_HOME=str(state), USERPROFILE=str(state))
    records = state / ("marimo" if os.name == "posix" else ".marimo") / record_directory
    script = tmp_path / "future_host.py"
    script.write_text(
        "import json, os, time, psutil\n"
        "from datetime import datetime, timezone\n"
        "from pathlib import Path\n"
        f"directory = Path({str(records)!r})\n"
        "directory.mkdir(mode=0o700, parents=True)\n"
        "p = psutil.Process()\n"
        "stamp = datetime.fromtimestamp(p.create_time(), timezone.utc).isoformat()\n"
        "data = {'version': 2, 'process': {'pid':p.pid, 'started_at':stamp}, 'unknown': True}\n"
        "fd = os.open(directory/'future.json', os.O_WRONLY|os.O_CREAT, 0o600)\n"
        "with os.fdopen(fd, 'w') as f:\n"
        "    json.dump(data, f)\n"
        "time.sleep(120)\n",
        encoding="utf-8",
    )
    with pytest.raises(HostError, match="version 2") as info:
        async with open_host(
            notebook,
            launcher=MarimoLauncher((sys.executable, str(script))),
            environment=env,
            startup_timeout=10,
        ):
            pytest.fail("The incompatible host was accepted")
    assert info.value.code == "unsupported-protocol"


@pytest.mark.asyncio
async def test_owned_command_with_no_discovery_record_names_expected_protocol(
    tmp_path: Path,
) -> None:
    notebook = tmp_path / "report.py"
    notebook.touch()
    with pytest.raises(HostError, match=r"host protocol v1.*Tested with marimo") as info:
        async with open_host(
            notebook,
            launcher=MarimoLauncher((sys.executable, "-c", "import time; time.sleep(120)")),
            startup_timeout=0.25,
        ):
            pytest.fail("The command exposed no host")
    assert info.value.code == "no-host-record"


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "posix", reason="POSIX orphan process lifetime")
async def test_owned_command_exit_reaps_its_detached_child(tmp_path: Path) -> None:

    notebook = tmp_path / "report.py"
    notebook.touch()
    pid_path = tmp_path / "pid"
    command = (
        "import os, subprocess, sys\n"
        "from pathlib import Path\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], "
        "start_new_session=True)\n"
        f"Path({str(pid_path)!r}).write_text(str(child.pid))\n"
        "os._exit(7)\n"
    )
    try:
        with pytest.raises(HostError, match="exited"):
            async with open_host(
                notebook, launcher=MarimoLauncher((sys.executable, "-c", command))
            ):
                pytest.fail("The failed launcher exposed no host")
        if psutil.pid_exists(int(pid_path.read_text())):
            assert psutil.Process(int(pid_path.read_text())).status() == psutil.STATUS_ZOMBIE
    finally:
        if pid_path.exists():
            with suppress(psutil.NoSuchProcess):
                psutil.Process(int(pid_path.read_text())).kill()


@pytest.mark.skipif(os.name != "posix", reason="POSIX orphan process lifetime")
@pytest.mark.parametrize("error", [OSError(0, "Undefined error"), SystemError("proc_environ")])
def test_cleanup_stops_an_orphan_after_an_unreadable_process(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def environ() -> dict[str, str]:
        raise error

    launched = time.time()
    info = {"uids": psutil.Process().uids(), "create_time": launched}
    scan = psutil.process_iter

    def unreadable_first(attrs: list[str]) -> Iterator[object]:
        yield SimpleNamespace(info=info, environ=environ)
        yield from scan(attrs)

    monkeypatch.setattr(psutil, "process_iter", unreadable_first)
    launcher = subprocess.Popen([sys.executable, "-c", ""])
    launcher.wait()
    with subprocess.Popen(
        [sys.executable, "-c", "import time; print(flush=True); time.sleep(120)"],
        env={**os.environ, _PROCESS_OWNER: "owner"},
        stdout=subprocess.PIPE,
        start_new_session=True,
    ) as child:
        try:
            assert child.stdout is not None
            child.stdout.readline()
            orphan = psutil.Process(child.pid)
            _stop(launcher, None, "owner", launched)
            assert not orphan.is_running()
        finally:
            child.kill()


@pytest.mark.asyncio
async def test_in_place_host_serves_original_file_with_child_environment_and_request_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "source"
    src.mkdir()
    notebook = src / "in_place.py"
    notebook.write_text(
        """import marimo
app = marimo.App()

@app.cell
def _():
    import os
    from pathlib import Path
    value = [os.getenv("EXPORT_CHILD_LABEL"), os.getenv("EXPORT_PARENT_LABEL")]
    Path("computed.txt").write_text("done")
    return (value,)
""",
        encoding="utf-8",
    )
    state = tmp_path / "state"
    environment = dict(os.environ)
    environment.update(
        XDG_STATE_HOME=str(state), USERPROFILE=str(state), EXPORT_CHILD_LABEL="child"
    )
    monkeypatch.setenv("EXPORT_PARENT_LABEL", "parent")
    keys = count()
    async with open_host(
        notebook,
        copy=False,
        launcher=MarimoLauncher(
            (sys.executable, "-m", "marimo"), arguments=("--base-url", "/reader")
        ),
        environment=environment,
        key_factory=lambda: f"private-host-{next(keys)}",
    ) as (host, (notebook_id,)):
        assert await host.resolve(notebook) == notebook_id
        assert not host.owns(notebook_id)
        records = state / ("marimo" if os.name == "posix" else ".marimo") / "hosts-v1"
        assert [r.url for r in discover_hosts(directory=records)] == [host.api_url]
        assert host.api_url.endswith("/reader/api/marimo/v1")
        await host.start(notebook_id)
        await host.run_cells(notebook_id)
        snapshot = await host.snapshot(notebook_id, kinds=("variable", "attachment"))
        variable = next(
            e.data["variable"]
            for e in snapshot
            if e.kind == "variable" and e.data["variable"]["name"] == "value"
        )
        read = await host.read_value(notebook_id, variable["id"], accept=("application/json",))
        assert isinstance(read.content, ValueMedia) and json.loads(read.content.data) == [
            "child",
            None,
        ]
        assert (src / "computed.txt").read_text() == "done"
        assert any(
            e.kind == "attachment"
            and (e.data["attachment"]["identity"] or "").startswith("private-host-")
            for e in snapshot
        )
    assert not discover_hosts(directory=records)


@pytest.mark.asyncio
async def test_private_copy_limit_applies_to_bytes_that_must_be_copied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    notebook = source / "analysis.py"
    notebook.write_bytes(b"12345")
    monkeypatch.setattr("marimo_export.host._copy._clone", lambda source, target: False)
    with pytest.raises(CopyLimitError) as caught:
        async with open_host(notebook, launcher=MarimoLauncher((sys.executable,)), copy_limit=4):
            pytest.fail("The five-byte notebook exceeds the copy limit")
    assert (caught.value.path, caught.value.size, caught.value.limit) == (source, 5, 4)


@pytest.mark.asyncio
async def test_failed_launch_reports_redacted_child_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    notebook = tmp_path / "analysis.py"
    notebook.touch()
    # Use deterministic non-credentials to check filtering at the diagnostic boundary.
    monkeypatch.setattr(
        "marimo_export.host._managed.secrets.token_urlsafe", lambda _: "example-startup-token"
    )
    launcher = (
        "import os, sys\n"
        "print('Sandbox selected' if '--sandbox' in sys.argv else 'Missing edit flag')\n"
        "print('Cannot load package in the selected environment', file=sys.stderr)\n"
        "print(sys.stdin.readline().strip(), os.environ['EXAMPLE_API_KEY'])\n"
        "sys.exit(17)\n"
    )
    with pytest.raises(HostError, match=r"exited \(17\)") as caught:
        async with open_host(
            notebook,
            launcher=MarimoLauncher((sys.executable, "-c", launcher), arguments=("--sandbox",)),
            environment={**os.environ, "EXAMPLE_API_KEY": "example-redaction-value"},
        ):
            pytest.fail("The launcher should exit")
    assert caught.value.code == "no-host-record"
    message = str(caught.value)
    assert "Sandbox selected" in message
    assert "Cannot load package" in message
    assert "example-startup-token" not in message and "example-redaction-value" not in message


def test_private_copy_can_clone_a_large_file_under_a_zero_copy_budget(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    notebook = source / "sample.py"
    notebook.write_text("amount = 42", encoding="utf-8")
    data = source / "data.bin"
    data.write_bytes(bytes(1_000_000))
    if not _clone(data, tmp_path / "probe"):
        pytest.skip("This filesystem needs full copies.")
    copied = copy_notebook(notebook, tmp_path / "snapshot", copy_limit=0)
    assert (copied.parent / "data.bin").read_bytes() == data.read_bytes()
    (copied.parent / "data.bin").write_bytes(b"edited")
    assert data.stat().st_size == 1_000_000


@pytest.mark.asyncio
async def test_start_timeout_reports_flushed_lines_and_omits_partial_credentials(
    tmp_path: Path,
) -> None:
    source = tmp_path / "report.py"
    source.touch()
    launcher = (
        "import sys,time\n"
        "print('Waiting to open the notebook', file=sys.stderr, flush=True)\n"
        "print('incomplete-example', end='', flush=True)\n"
        "time.sleep(60)\n"
    )
    with pytest.raises(HostError, match="Waiting to open the notebook") as caught:
        async with open_host(
            source, launcher=MarimoLauncher((sys.executable, "-c", launcher)), startup_timeout=1.0
        ):
            pytest.fail("The host should time out")
    assert caught.value.code == "no-host-record"
    assert "incomplete-example" not in str(caught.value)


@pytest.mark.asyncio
async def test_catalog_timeout_after_discovery_uses_client_timeout_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "report.py"
    source.write_text("import marimo\napp = marimo.App()\n", encoding="utf-8")

    async def catalog_timeout(*args: object) -> None:
        raise TimeoutError

    monkeypatch.setattr(HostClient, "_opened_files", catalog_timeout)
    with pytest.raises(HostError, match="become ready") as caught:
        async with open_host(source, launcher=MarimoLauncher((sys.executable, "-m", "marimo"))):
            pytest.fail("The catalog should time out")
    assert caught.value.code == "timeout"


@pytest.mark.asyncio
async def test_host_readiness_and_client_calls_have_independent_deadlines(tmp_path: Path) -> None:
    source = tmp_path / "report.py"
    source.write_text(
        "import marimo\napp = marimo.App()\n\n"
        "@app.cell\ndef _():\n    import time\n\n    time.sleep(1)\n    return\n",
        encoding="utf-8",
    )
    async with open_host(
        source,
        launcher=MarimoLauncher((sys.executable, "-m", "marimo")),
        startup_timeout=30.0,
        timeout=0.000001,
    ) as (host, (notebook_id,)):
        # The run outlasts the deadline even on a clock that ticks every 15 ms.
        with pytest.raises(HostError) as caught:
            await host.run_cells(notebook_id)
        assert caught.value.code == "timeout"


@pytest.mark.asyncio
async def test_missing_host_executable_identifies_the_requested_filename(tmp_path: Path) -> None:
    notebook = tmp_path / "report.py"
    notebook.touch()
    executable = str(tmp_path / "missing-marimo")
    with pytest.raises(FileNotFoundError, match="Executable not found") as caught:
        async with open_host(notebook, launcher=MarimoLauncher((executable,))):
            pytest.fail("The requested executable is absent")
    assert caught.value.filename == executable
