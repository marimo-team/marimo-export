from __future__ import annotations

import json
import os
import shutil
import sys
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path

import psutil
import pytest
from marimo_export.host._copy import copy_notebook
from marimo_export.host._discovery import discover_hosts
from marimo_export.host._managed import open_host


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


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlinks")
def test_private_notebook_refuses_link_outside_source(tmp_path: Path) -> None:
    source = tmp_path / "notebooks"
    source.mkdir()
    notebook = source / "report.py"
    notebook.touch()
    (source / "parent").symlink_to(source.parent, target_is_directory=True)
    with pytest.raises(ValueError, match="outside the copy"):
        copy_notebook(notebook, tmp_path / "copy")


@pytest.mark.asyncio
async def test_owned_hosts_reuse_the_authored_cache_on_private_copies(tmp_path: Path) -> None:
    parent = tmp_path / "author"
    parent.mkdir()
    counter = tmp_path / "work"
    counter.touch()
    notebook = parent / "analysis.py"
    notebook.write_text(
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
        async with open_host(notebook, command=(sys.executable, "-m", "marimo")) as (
            host,
            notebook_id,
        ):
            assert await host.resolve(notebook) is None
            await host.start(notebook_id)
            run = await host.run_cells(notebook_id)
            assert run["state"]["outcome"]["kind"] == "succeeded"
        assert not (parent / "private.txt").exists()
        assert all(record.url != host.api_url for record in discover_hosts())
    assert counter.read_text(encoding="utf-8") == "run"


@pytest.mark.asyncio
@pytest.mark.parametrize("record_directory", ["hosts-v1", "hosts-v2"])
async def test_owned_discovery_reports_only_its_process_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record_directory: str
) -> None:
    from marimo_export.host._client import HostError

    project = tmp_path / "project"
    project.mkdir()
    notebook = project / "report.py"
    notebook.touch()
    state = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    monkeypatch.setattr(
        "marimo_export.host._managed._directory", lambda: state / "marimo" / "hosts-v1"
    )
    script = tmp_path / "future_host.py"
    script.write_text(
        "import json, os, time, psutil\n"
        "from datetime import datetime, timezone\n"
        "from pathlib import Path\n"
        f"directory = Path({str(state / 'marimo' / record_directory)!r})\n"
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
        async with open_host(notebook, command=(sys.executable, str(script)), timeout=10):
            pytest.fail("The incompatible host was accepted")
    assert info.value.code == "unsupported-protocol"


@pytest.mark.asyncio
async def test_owned_command_with_no_discovery_record_names_expected_protocol(
    tmp_path: Path,
) -> None:
    from marimo_export.host._client import HostError

    notebook = tmp_path / "report.py"
    notebook.touch()
    with pytest.raises(HostError, match=r"host protocol v1.*Tested with marimo") as info:
        async with open_host(
            notebook,
            command=(sys.executable, "-c", "import time; time.sleep(120)"),
            timeout=0.25,
        ):
            pytest.fail("The command exposed no host")
    assert info.value.code == "timeout"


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
        with pytest.raises(RuntimeError, match="exited"):
            async with open_host(notebook, command=(sys.executable, "-c", command)):
                pytest.fail("The failed launcher exposed no host")
        if psutil.pid_exists(int(pid_path.read_text())):
            assert psutil.Process(int(pid_path.read_text())).status() == psutil.STATUS_ZOMBIE
    finally:
        if pid_path.exists():
            with suppress(psutil.NoSuchProcess):
                psutil.Process(int(pid_path.read_text())).kill()
