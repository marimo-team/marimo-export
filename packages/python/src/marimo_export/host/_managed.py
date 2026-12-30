"""Launch an owned Host Protocol v1 server over a private copy of a notebook folder."""

from __future__ import annotations

import errno
import functools
import math
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import (
    AsyncGenerator,
    Callable,
    Collection,
    Generator,
    Iterable,
    Mapping,
)
from contextlib import asynccontextmanager, contextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict
from urllib.parse import urlsplit

import anyio
import msgspec

from marimo_export._diagnostics import record_cleanup_failure

from ._copy import copy_notebook, link_cache
from ._discovery import HostRecord, _read, _Record, hosts_directory, owned_records
from ._startup_output import StartupOutput

if TYPE_CHECKING:
    from typing_extensions import Unpack

    from marimo_export.host._windows_job import WindowsJob

    from ._adapters import HostAdapter, HostDrivers
    from ._client import HostClient
    from .launchers import HostLauncher


def _port_number() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _port_busy(port: int) -> bool:
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as error:
            return error.errno == errno.EADDRINUSE
    return False


def _record_for_process(directory: Path, pid: int, port: int) -> HostRecord | None:
    import psutil

    try:
        parent = psutil.Process(pid)
        family = {p.pid for p in parent.children(recursive=True)} | {parent.pid}
    except psutil.NoSuchProcess:
        return None
    for record in owned_records(directory, family):
        url = urlsplit(record.url)
        if url.port != port:
            continue
        try:
            # marimo publishes discovery before binding. Verify the listener
            # belongs to the recorded process before transmitting its token.
            listeners = psutil.Process(record.pid).net_connections(kind="tcp")
            if any(
                c.status == psutil.CONN_LISTEN and c.laddr == (url.hostname, url.port or 80)
                for c in listeners
            ):
                return record
        except psutil.NoSuchProcess:
            continue
    return None


_PROCESS_OWNER = "_MARIMO_EXPORT_HOST_OWNER"


def _stop(
    process: subprocess.Popen[bytes],
    job: WindowsJob | None,
    owner: str,
    launched: float,
) -> None:
    import psutil

    if job is not None:
        try:
            job.terminate()
            if not job.wait(5):
                raise TimeoutError("The owned host process tree did not stop.")
        finally:
            job.close()
            process.wait(timeout=5)
        return
    children: set[psutil.Process] = set()
    if process.poll() is None:
        with suppress(psutil.NoSuchProcess):
            children.update(psutil.Process(process.pid).children(recursive=True))
        if os.name == "posix":
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)

    if os.name == "posix":
        # A kernel can start its own session. After its launcher exits it
        # disappears from the parent's descendant list. Check the inherited
        # ownership marker before taking ownership of an orphaned process.
        uid = os.geteuid()
        for candidate in psutil.process_iter(["create_time", "uids"]):
            # On macOS, psutil can fail to translate the error for a process
            # that is exiting. environ() then raises OSError or SystemError.
            with suppress(psutil.NoSuchProcess, psutil.AccessDenied, OSError, SystemError):
                uids = candidate.info["uids"]
                start = candidate.info["create_time"]
                if (
                    uids
                    and uids.effective == uid
                    and start
                    and start >= launched - 1
                    and candidate.environ().get(_PROCESS_OWNER) == owner
                ):
                    children.add(candidate)
    for child in children:
        with suppress(psutil.NoSuchProcess):
            child.terminate()
    _, survivors = psutil.wait_procs(children, timeout=2)
    for child in survivors:
        with suppress(psutil.NoSuchProcess):
            child.kill()
    _, survivors = psutil.wait_procs(survivors, timeout=3)
    for child in survivors:
        with suppress(psutil.NoSuchProcess):
            if child.is_running() and child.status() != psutil.STATUS_ZOMBIE:
                raise TimeoutError("A process started by the owned host did not stop.")


@contextmanager
def _cleanup(operation: str) -> Generator[None, None, None]:
    primary = sys.exc_info()[1]
    try:
        with anyio.CancelScope(shield=True):
            yield
    except Exception as error:
        if primary is None:
            raise
        record_cleanup_failure(primary, operation, error)


def _remove_record(record: HostRecord, directory: Path) -> None:
    path = directory / f"{record.id}.json"
    data = _read(path)
    if data is None:
        return
    try:
        current = msgspec.json.decode(data, type=_Record)
    except msgspec.DecodeError:
        return
    if current.version == 1 and current.token == record.token and current.process.pid == record.pid:
        path.unlink(missing_ok=True)


def _share_nested_caches(
    files: Mapping[str, Path],
    project: Path,
    copied: Path,
    source_prefix: Path | None,
    target_prefix: Path | None,
) -> None:
    for directory in {file.parent for file in files.values()}:
        if (
            directory != copied
            and directory.resolve() == directory
            and directory.is_relative_to(copied)
        ):
            original = project / directory.relative_to(copied)
            if original.is_dir() and original.resolve() == original:
                link_cache(original, directory, source_prefix, target_prefix)


class LaunchOptions(TypedDict, total=False):
    """Options for the host process and private copy that `open_host` launches.

    `open_host` and `record_notebook` accept each key as a keyword argument.
    """

    launcher: HostLauncher
    """The host process to start. Defaults to `MarimoLauncher()`."""
    environment: Mapping[str, str] | None
    """The child's complete environment. Defaults to this process's environment."""
    share_cache: bool
    """Link the copy's computation cache to the author's cache. Defaults to `True`."""
    copy_limit: int | None
    """Bytes the copy may write on a filesystem that requires a full copy."""
    exclude: Collection[str]
    """Project-relative glob patterns that the copy omits."""
    startup_timeout: float
    """Seconds for the process to publish its record and catalog. Defaults to 60."""
    timeout: float
    """Seconds for each request on the yielded client. Defaults to 30."""


@asynccontextmanager
async def open_host(
    notebook: str | Path,
    *,
    key_factory: Callable[[], str] | None = None,
    copy: bool = True,
    required_operations: Collection[str] = ("runtime.start", "runtime.run"),
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
    **options: Unpack[LaunchOptions],
) -> AsyncGenerator[tuple[HostClient, tuple[str, ...]], None]:
    """Serve a notebook file or directory and yield the client and cataloged notebook IDs.

    The launcher starts the host process. A private copy shares the author's
    computation cache by default. When the author's folder refuses the cache
    directory, the copy uses a private cache for this launch. Pass
    `share_cache=False` to give the copy a fresh cache. Pass `copy=False` to
    edit the author's notebook in place, using its own cache. `adapters` and
    `drivers` configure the yielded client. `options` takes the keys of
    `LaunchOptions`.
    """

    from ._client import TESTED_HOST, HostClient, HostError, ProjectCopy
    from .launchers import HostLauncher

    unknown = options.keys() - LaunchOptions.__optional_keys__
    if unknown:
        raise TypeError(f"Unknown open_host options: {', '.join(sorted(unknown))}.")
    from ._marimo_launch import MarimoLauncher

    launcher = options.get("launcher")
    if launcher is None:
        launcher = MarimoLauncher()
    environment = options.get("environment")
    share_cache = options.get("share_cache", True)
    copy_limit = options.get("copy_limit")
    exclude = options.get("exclude", ())
    startup_timeout = options.get("startup_timeout", 60.0)
    timeout = options.get("timeout", 30.0)
    if not isinstance(launcher, HostLauncher):
        raise TypeError("launcher must be a HostLauncher.")
    tested = f" {TESTED_HOST}" if isinstance(launcher, MarimoLauncher) else ""
    if not isinstance(copy, bool):
        raise TypeError("copy must be a boolean.")
    if not isinstance(share_cache, bool):
        raise TypeError("share_cache must be a boolean.")
    if not copy and not share_cache:
        raise ValueError("share_cache=False requires a private copy.")
    if copy_limit is not None and (type(copy_limit) is not int or copy_limit < 0 or not copy):
        raise ValueError("copy_limit requires a private copy and a nonnegative byte count.")
    if exclude and not copy:
        raise ValueError("exclude requires a private copy.")
    if key_factory is not None and not callable(key_factory):
        raise TypeError("key_factory must be callable.")
    adapters = tuple(adapters)
    if not math.isfinite(startup_timeout) or startup_timeout <= 0:
        raise ValueError("startup_timeout must be finite and positive.")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive.")
    source = Path(notebook).expanduser().absolute()
    directory = source.is_dir()
    if source.is_symlink() or not (directory or source.is_file()):
        raise ValueError(f"Expected a notebook file or project directory: {source}")
    source = source.resolve(strict=True)
    project = source if directory else source.parent
    child_env = dict(os.environ if environment is None else environment)
    temporary = tempfile.TemporaryDirectory(prefix="marimo-export-host-") if copy else None
    try:
        served = source
        source_prefix = target_prefix = None
        if temporary is not None:
            scratch = Path(temporary.name).resolve()
            target = scratch / (project.name or "project")
            for key, value in child_env.items():
                if not value or (
                    key != "PYTHONPYCACHEPREFIX"
                    and (os.name != "nt" or key.upper() != "PYTHONPYCACHEPREFIX")
                ):
                    continue
                # Interpret a relative prefix in the author's project. Session
                # state and bytecode stay under the launch's temporary directory.
                source_prefix = (project / value).resolve()
                target_prefix = scratch / f"{target.name}.pycache"
                child_env[key] = str(target_prefix)
            served = await anyio.to_thread.run_sync(
                functools.partial(
                    copy_notebook,
                    source,
                    target,
                    copy_limit,
                    exclude,
                    share_cache=share_cache and source_prefix is None,
                )
            )
            if share_cache and source_prefix is not None:
                await anyio.to_thread.run_sync(
                    link_cache, project, target, source_prefix, target_prefix
                )
        working_directory = served if directory else served.parent
        records = working_directory / hosts_directory(child_env)
        token = secrets.token_urlsafe(32)
        deadline = anyio.current_time() + startup_timeout
        while True:
            port = _port_number()
            owner = secrets.token_hex(16)
            launch = launcher.command(served, port=port, secret=token)
            launch_env = {**child_env, **launch.environment}
            executable = shutil.which(
                launch.argv[0], path=os.pathsep.join(os.get_exec_path(launch_env))
            )
            if executable is None:
                raise FileNotFoundError(errno.ENOENT, "Executable not found", launch.argv[0])
            launched = time.time()
            process = subprocess.Popen(
                [os.path.abspath(executable), *launch.argv[1:]],
                cwd=working_directory,
                env={**launch_env, _PROCESS_OWNER: owner},
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
                start_new_session=os.name == "posix",
                creationflags=0 if os.name != "nt" else 0x00000004,
            )
            job = None
            record = None
            output = None
            started = False
            try:
                assert process.stdout is not None
                output = StartupOutput(process.stdout)
                if os.name == "nt":
                    from marimo_export.host._windows_job import WindowsJob

                    job = WindowsJob.create_for_process(process.pid)
                assert process.stdin is not None
                # A launcher that exits immediately may close stdin before the
                # token write. Report its exit through discovery with its output.
                with suppress(BrokenPipeError), process.stdin as stream:
                    stream.write(launch.stdin)
                with anyio.move_on_after(max(0, deadline - anyio.current_time())) as wait:
                    while record is None:
                        if process.poll() is not None:
                            if _port_busy(port) and anyio.current_time() < deadline:
                                break
                            raise HostError(
                                "no-host-record",
                                f"The {launcher.name} host exited ({process.returncode}) before "
                                f"publishing its host protocol v1 record.{tested}",
                            )
                        record = await anyio.to_thread.run_sync(
                            _record_for_process, records, process.pid, port
                        )
                        if record is None:
                            await anyio.sleep(0.05)
                if wait.cancelled_caught:
                    raise HostError(
                        "no-host-record",
                        f"The owned host did not publish a usable host protocol v1 record "
                        f"within {startup_timeout:g} s.{tested}",
                    )
                if record is None:
                    continue
                client = HostClient(
                    record.url,
                    record.token,
                    access_token=launch.access_token,
                    timeout=startup_timeout,
                    key_factory=key_factory,
                    adapters=adapters,
                    drivers=drivers,
                    name=record.name,
                )
                try:
                    with anyio.fail_after(max(0, deadline - anyio.current_time())):
                        files = await client._opened_files(served, directory, required_operations)
                        if copy and share_cache:
                            await anyio.to_thread.run_sync(
                                _share_nested_caches,
                                files,
                                project,
                                working_directory,
                                source_prefix,
                                target_prefix,
                            )
                        if copy:
                            client._copy = ProjectCopy(project, working_directory, files)
                    client.timeout = timeout
                    started = True
                    output.discard()
                    yield client, tuple(files)
                finally:
                    with _cleanup("host HTTP client"):
                        await client.aclose()
                return
            except Exception as error:
                if started or output is None:
                    raise
                sensitive = [
                    value
                    for key, value in child_env.items()
                    if any(
                        word in key.upper()
                        for word in ("TOKEN", "KEY", "SECRET", "PASSWORD", "CREDENTIAL", "AUTH")
                    )
                ]
                sensitive.extend((token, owner))
                if record is not None:
                    sensitive.append(record.token)
                detail = output.diagnostic(sensitive, exited=process.poll() is not None)
                if isinstance(error, TimeoutError):
                    error = HostError(
                        "timeout",
                        f"The owned host did not become ready within {startup_timeout:g} s."
                        f"{tested}",
                    )
                if not detail:
                    raise error
                if isinstance(error, HostError):
                    raise HostError(
                        error.code,
                        f"{error} Child output: {detail}",
                        status=error.status,
                        problem=error.problem,
                    ) from error
                raise RuntimeError(f"{error} Child output: {detail}") from error
            finally:
                try:
                    with _cleanup("owned host process"):
                        await anyio.to_thread.run_sync(_stop, process, job, owner, launched)
                        if output is not None:
                            await anyio.to_thread.run_sync(output.join)
                        elif process.stdout is not None:
                            process.stdout.close()
                finally:
                    if record is not None:
                        with _cleanup("owned discovery record"):
                            _remove_record(record, records)
    finally:
        if temporary is not None:
            with _cleanup("private notebook directory"):
                await anyio.to_thread.run_sync(temporary.cleanup)
