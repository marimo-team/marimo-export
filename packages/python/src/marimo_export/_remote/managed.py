from __future__ import annotations

import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol, cast

import psutil

from marimo_export._diagnostics import record_cleanup_failure, safe_diagnostic
from marimo_export._marimo.managed_server import owned_host_token
from marimo_export._remote.client import HostKernelTransport
from marimo_export._remote.host import HostClient
from marimo_export.errors import TransportError
from marimo_export.integration import _owned_session_environment

_LOG_LIMIT = 8192
_LOG_TAIL_LINES = 3
_LOG_TAIL_LINE_LIMIT = 240
_START_ATTEMPTS = 5
# uvicorn logs the bind OSError and exits. Linux, macOS, and Windows report
# errno 98, 48, and 10048. POSIX messages also carry the strerror text.
_ADDRESS_IN_USE = re.compile(
    r"EADDRINUSE|\[Errno (?:48|98|10048)\]|address already in use",
    re.IGNORECASE,
)
_MANAGED_CACHE_COMPAT_ENV = "MARIMO_EXPORT_MANAGED_CACHE_COMPAT"
_MANAGED_CACHE_ACTIVATION_ENV = "MARIMO_EXPORT_MANAGED_CACHE_ACTIVATION"
_MANAGED_CACHE_TOKEN_ENV = "MARIMO_EXPORT_MANAGED_CACHE_TOKEN"
_MANAGED_SOURCE_ENV = "MARIMO_EXPORT_MANAGED_SOURCE"
_MANAGED_SNAPSHOT_ENV = "MARIMO_EXPORT_MANAGED_SNAPSHOT"
_KERNEL_LIFESPAN_ALLOWLIST_ENV = "MARIMO_KERNEL_LIFESPAN_ALLOWLIST"
_KERNEL_LIFESPAN_DENYLIST_ENV = "MARIMO_KERNEL_LIFESPAN_DENYLIST"
_KERNEL_LIFESPAN_NAME = "marimo-export"
_MARIMO_ANCESTOR_PID_ENV = "MARIMO_ANCESTOR_PID"


@dataclass(frozen=True, slots=True)
class _ActivationTimings:
    session_start_seconds: float
    initial_autorun_seconds: float


class _ProcessTreeOwner(Protocol):
    def terminate(self) -> None: ...

    def wait(self, timeout: float) -> bool: ...

    def close(self) -> None: ...


class ManagedServer:
    """One authenticated loopback marimo server owned by a build."""

    def __init__(
        self,
        notebook: Path,
        *,
        timeout: float,
        runtime_notebook: Path | None = None,
    ) -> None:
        self.notebook = notebook.resolve()
        self._owned_copy = runtime_notebook is not None
        self.timeout = timeout
        self.access_token = ""
        self.notebook_id = ""
        self.host: HostClient
        self.transport: HostKernelTransport
        self.port = 0
        self.base_url = ""
        self._temporary = tempfile.TemporaryDirectory(prefix="marimo-export-build-")
        temporary_path = Path(self._temporary.name)
        self._log_path = temporary_path / "server.log"
        self._log_file: BinaryIO = self._log_path.open("wb")
        self._process: subprocess.Popen[bytes] | None = None
        self._windows_job: _ProcessTreeOwner | None = None
        self._owned_groups: set[int] = set()
        self._activation_path = temporary_path / "kernel-cache-active"
        self._activation_token = secrets.token_hex(32)
        environment = dict(os.environ)
        environment.update(
            {
                _MANAGED_CACHE_COMPAT_ENV: "1",
                _MANAGED_CACHE_ACTIVATION_ENV: str(self._activation_path),
                _MANAGED_CACHE_TOKEN_ENV: self._activation_token,
                _MANAGED_SNAPSHOT_ENV: str(self.notebook),
                _MANAGED_SOURCE_ENV: str((runtime_notebook or self.notebook).resolve()),
                _MARIMO_ANCESTOR_PID_ENV: str(os.getpid()),
                "MARIMO_SKIP_UPDATE_CHECK": "1",
                "NO_COLOR": "1",
            }
        )
        environment.update(_owned_session_environment())
        try:
            _require_kernel_lifespan_policy(environment)
            self._start(self.notebook, environment)
        except BaseException as error:
            try:
                self._stop_process()
            except BaseException as cleanup_error:
                record_cleanup_failure(error, "managed process cleanup", cleanup_error)
            try:
                self._close_files()
            except BaseException as cleanup_error:
                record_cleanup_failure(error, "managed file cleanup", cleanup_error)
            raise

    def _start_runtime(self) -> None:
        if self.notebook_id:
            raise RuntimeError("managed notebook runtime is already active")
        notebook = next(
            (
                item
                for item in self.host.notebooks()
                if item.path is not None and Path(item.path) == self.notebook
            ),
            None,
        )
        if notebook is None:
            raise TransportError(
                "the managed notebook is missing from the host catalog",
                code="server_start_failed",
            )
        self.host.start(notebook.id)
        self.notebook_id = notebook.id
        self._record_owned_process_groups()

    def activate(self) -> _ActivationTimings:
        """Start the notebook runtime and validate its initial cell run."""

        session_started = time.monotonic()
        phase = "kernel readiness"
        try:
            self._start_runtime()
            phase = "kernel instantiation"
            # The host instantiates on the first run. Enter the kernel lifespan
            # and confirm the cache lease before executing authored cells.
            self.host.execute(self.notebook_id, "pass")
            self._require_cache_activation()
            session_start_seconds = time.monotonic() - session_started
            autorun_started = time.monotonic()
            phase = "initial notebook run"
            self.host.run_cells(self.notebook_id)
        except TransportError as error:
            if error.code == "host_timeout":
                raise TransportError(
                    f"the managed marimo {phase} timed out",
                    code="server_start_failed",
                ) from error
            raise
        self._record_owned_process_groups()
        return _ActivationTimings(
            session_start_seconds=session_start_seconds,
            initial_autorun_seconds=time.monotonic() - autorun_started,
        )

    def stop(self) -> None:
        """Stop the runtime and reap the process tree before releasing its files."""

        failures: list[BaseException] = []
        owned_groups = set(getattr(self, "_owned_groups", set()))
        try:
            owned_groups.update(self._owned_process_groups())
        except BaseException as error:
            failures.append(error)
        try:
            self._request_server_shutdown()
        except BaseException as error:
            failures.append(error)
        try:
            self._stop_process(owned_groups)
        except BaseException as error:
            failures.append(error)
        try:
            self._close_files()
        except BaseException as error:
            failures.append(error)
        if failures:
            cancellation = next(
                (failure for failure in failures if not isinstance(failure, Exception)),
                None,
            )
            if cancellation is not None:
                for failure in failures:
                    if failure is not cancellation:
                        record_cleanup_failure(cancellation, "managed cleanup", failure)
                raise cancellation
            first_failure = failures[0]
            raise TransportError(
                "the managed marimo server could not be stopped",
                code="server_shutdown_failed",
                details={
                    "failures": [safe_diagnostic(type(failure).__name__) for failure in failures]
                },
            ) from first_failure

    def _start(self, notebook: Path, environment: Mapping[str, str]) -> None:
        deadline = time.monotonic() + self.timeout
        for attempt in range(1, _START_ATTEMPTS + 1):
            self._spawn(notebook, environment)
            try:
                self._send_access_token()
                self._wait_ready(deadline)
                return
            except TransportError:
                # The allocated port is free when chosen but marimo binds it
                # seconds later, after imports. Another process may take it first.
                lost_port = (
                    attempt < _START_ATTEMPTS
                    and time.monotonic() < deadline
                    and self._exited_on_address_in_use()
                )
                if not lost_port:
                    raise
                self._stop_process()
                self._owned_groups.clear()
                self._log_file.close()
                self._log_file = self._log_path.open("wb")

    def _spawn(self, notebook: Path, environment: Mapping[str, str]) -> None:
        self.access_token = secrets.token_urlsafe(32)
        self.port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "marimo_export._marimo.managed_server",
                "edit",
                str(notebook),
                "--headless",
                *(["--config", "runtime.cache_cells=true"] if self._owned_copy else []),
                "--token-password-file",
                "-",
                "--no-skew-protection",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
            ],
            cwd=notebook.parent,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
            creationflags=_managed_creation_flags(),
            start_new_session=sys.platform != "win32",
        )
        if sys.platform == "win32":
            self._windows_job = _own_windows_process_tree(self._process)
        else:
            self._owned_groups.add(self._process.pid)

    def _exited_on_address_in_use(self) -> bool:
        process = self._process
        return (
            process is not None
            and process.poll() is not None
            and _ADDRESS_IN_USE.search(self._log_text()) is not None
        )

    def _wait_ready(self, deadline: float) -> None:
        while True:
            process = self._process
            if process is None:
                raise RuntimeError("managed process was not started")
            return_code = process.poll()
            if return_code is not None:
                raise self._startup_failure(
                    "the managed marimo server exited during startup",
                    return_code=return_code,
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise self._startup_failure("the managed marimo server did not become ready")
            api_url = f"{self.base_url}/api/marimo/v1"
            token = owned_host_token(process.pid, api_url)
            # The host writes its record during startup, before uvicorn binds.
            # Wait for this process to own the listener before sending credentials.
            if token is not None and self._owns_listener(process.pid):
                self.host = HostClient(api_url, token=token, timeout=self.timeout)
                self.transport = HostKernelTransport(
                    host=self.host,
                    asset_url=self.base_url,
                    access_token=self.access_token,
                    timeout=self.timeout,
                )
                return
            time.sleep(min(0.05, remaining))

    def _owns_listener(self, pid: int) -> bool:
        try:
            sockets = psutil.Process(pid).net_connections(kind="tcp4")
        except psutil.NoSuchProcess:
            return False
        except psutil.Error as error:
            raise self._startup_failure("could not inspect the managed server listener") from error
        return any(
            connection.status == psutil.CONN_LISTEN and connection.laddr == ("127.0.0.1", self.port)
            for connection in sockets
        )

    def _send_access_token(self) -> None:
        process = self._process
        stream = None if process is None else process.stdin
        if process is None or stream is None:
            raise RuntimeError("managed process token input is unavailable")
        primary: BaseException | None = None
        try:
            payload = f"{self.access_token}\n".encode()
            if stream.write(payload) != len(payload):
                raise BrokenPipeError("managed token input accepted a partial write")
            stream.flush()
        except BaseException as error:
            if isinstance(error, Exception):
                primary = self._startup_failure(
                    "the managed marimo server did not accept its access token",
                    return_code=process.poll(),
                )
                primary.__cause__ = error
            else:
                primary = error
        finally:
            try:
                stream.close()
            except BaseException as error:
                if primary is None:
                    if isinstance(error, Exception):
                        primary = self._startup_failure(
                            "the managed marimo token input could not be closed",
                            return_code=process.poll(),
                        )
                        primary.__cause__ = error
                    else:
                        primary = error
                else:
                    record_cleanup_failure(primary, "managed token input cleanup", error)
        if primary is not None:
            raise primary

    def _request_server_shutdown(self) -> None:
        if self.notebook_id and self._process is not None and self._process.poll() is None:
            self.host.stop(self.notebook_id, timeout=min(self.timeout, 2.0))

    def _require_cache_activation(self) -> None:
        try:
            value = self._activation_path.read_text(encoding="utf-8")
        except OSError as error:
            raise TransportError(
                "the managed marimo kernel did not activate cache integration",
                code="server_start_failed",
            ) from error
        if value != self._activation_token:
            raise TransportError(
                "the managed marimo kernel returned an invalid cache activation",
                code="server_start_failed",
            )

    def _record_owned_process_groups(self) -> None:
        self._owned_groups.update(self._owned_process_groups())

    def _stop_process(self, owned_groups: set[int] | None = None) -> None:
        process = self._process
        tree_owner = getattr(self, "_windows_job", None)
        if process is None and tree_owner is None:
            return
        failures: list[BaseException] = []
        reaped = process is None

        def is_running() -> bool:
            if reaped or process is None:
                return False
            try:
                return process.poll() is None
            except BaseException as error:
                failures.append(error)
                return True

        groups = owned_groups
        if groups is None and process is not None:
            groups = set(getattr(self, "_owned_groups", set()))
            try:
                groups.update(self._owned_process_groups())
            except BaseException as error:
                failures.append(error)
                if sys.platform != "win32":
                    groups.add(process.pid)
        if groups is None:
            groups = set()
        tree_terminated = False
        if sys.platform == "win32" and tree_owner is not None:
            try:
                tree_owner.terminate()
                tree_terminated = True
            except BaseException as error:
                failures.append(error)
            if tree_terminated:
                try:
                    if not tree_owner.wait(min(self.timeout, 5.0)):
                        raise TransportError(
                            "the managed marimo process tree did not stop",
                            code="server_shutdown_failed",
                        )
                except BaseException as error:
                    failures.append(error)
        if process is not None and is_running():
            try:
                self._signal_process(process, force=False)
            except BaseException as error:
                failures.append(error)
            try:
                process.wait(timeout=self.timeout)
                reaped = True
            except subprocess.TimeoutExpired:
                pass
            except BaseException as error:
                failures.append(error)
        if process is not None and is_running():
            try:
                self._signal_process(process, force=True)
            except BaseException as error:
                failures.append(error)
            try:
                process.wait(timeout=min(self.timeout, 5.0))
                reaped = True
            except subprocess.TimeoutExpired:
                pass
            except BaseException as error:
                failures.append(error)
        if sys.platform != "win32" and process is not None:
            try:
                self._kill_owned_process_groups(groups)
            except BaseException as error:
                failures.append(error)
            if is_running():
                try:
                    process.wait(timeout=min(self.timeout, 1.0))
                    reaped = True
                except subprocess.TimeoutExpired:
                    pass
                except BaseException as error:
                    failures.append(error)
        if process is not None:
            if is_running():
                failures.append(
                    TransportError(
                        "the managed marimo process did not stop",
                        code="server_shutdown_failed",
                    )
                )
            else:
                self._process = None
        if tree_owner is not None:
            try:
                tree_owner.close()
            except BaseException as error:
                failures.append(error)
            else:
                self._windows_job = None
        if failures:
            cancellation = next(
                (failure for failure in failures if not isinstance(failure, Exception)),
                None,
            )
            if cancellation is not None:
                for failure in failures:
                    if failure is not cancellation:
                        record_cleanup_failure(cancellation, "managed process cleanup", failure)
                raise cancellation
            first_failure = failures[0]
            raise TransportError(
                "the managed marimo process tree did not stop cleanly",
                code="server_shutdown_failed",
                details={
                    "failures": [safe_diagnostic(type(failure).__name__) for failure in failures]
                },
            ) from first_failure

    def _owned_process_groups(self) -> set[int]:
        process = self._process
        if process is None or sys.platform == "win32" or process.poll() is not None:
            return set()
        groups = {process.pid}
        try:
            descendants = psutil.Process(process.pid).children(recursive=True)
        except psutil.NoSuchProcess:
            descendants = []
        except psutil.Error as error:
            raise TransportError(
                "the managed marimo process tree could not be inspected",
                code="server_shutdown_failed",
            ) from error
        for descendant in descendants:
            try:
                group_id = os.getpgid(descendant.pid)
            except ProcessLookupError:
                continue
            except OSError as error:
                raise TransportError(
                    "the managed marimo process tree could not be inspected",
                    code="server_shutdown_failed",
                ) from error
            # A descendant that exited after the snapshot may have handed its
            # PID to an unrelated process. is_running() compares creation times.
            if descendant.is_running():
                groups.add(group_id)
        groups.discard(os.getpgrp())
        return groups

    @staticmethod
    def _kill_owned_process_groups(groups: set[int]) -> None:
        failures: list[BaseException] = []
        try:
            live_groups = ManagedServer._live_process_groups(groups)
        except BaseException as error:
            failures.append(error)
            live_groups = {
                group_id for group_id in groups if group_id > 0 and group_id != os.getpgrp()
            }
        for group_id in sorted(live_groups):
            try:
                os.killpg(group_id, signal.SIGKILL)
            except ProcessLookupError:
                continue
            except PermissionError as error:
                try:
                    if group_id not in ManagedServer._live_process_groups({group_id}):
                        continue
                except BaseException as probe_error:
                    failures.append(probe_error)
                failures.append(error)
            except BaseException as error:
                failures.append(error)
                if isinstance(error, Exception):
                    continue
                try:
                    os.killpg(group_id, signal.SIGKILL)
                except ProcessLookupError:
                    continue
                except BaseException as retry_error:
                    failures.append(retry_error)
        if failures:
            cancellation = next(
                (failure for failure in failures if not isinstance(failure, Exception)),
                None,
            )
            if cancellation is not None:
                for failure in failures:
                    if failure is not cancellation:
                        record_cleanup_failure(
                            cancellation,
                            "managed process group cleanup",
                            failure,
                        )
                raise cancellation
            raise TransportError(
                "the managed marimo process groups could not be stopped",
                code="server_shutdown_failed",
                details={
                    "failures": [safe_diagnostic(type(failure).__name__) for failure in failures]
                },
            ) from failures[0]

    @staticmethod
    def _live_process_groups(groups: set[int]) -> set[int]:
        candidates = {group for group in groups if group > 0 and group != os.getpgrp()}
        if not candidates:
            return set()
        try:
            pids = psutil.pids()
        except (OSError, psutil.Error):
            return candidates
        live: set[int] = set()
        for pid in pids:
            try:
                group_id = os.getpgid(pid)
                if group_id in candidates and (
                    psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
                ):
                    live.add(group_id)
            except (ProcessLookupError, psutil.NoSuchProcess):
                continue
            except (OSError, psutil.Error):
                return candidates
        return live

    @staticmethod
    def _signal_process(
        process: subprocess.Popen[bytes],
        *,
        force: bool,
    ) -> None:
        if sys.platform == "win32":
            if force:
                process.kill()
            else:
                process.terminate()
            return
        with suppress(ProcessLookupError):
            os.killpg(
                process.pid,
                signal.SIGKILL if force else signal.SIGTERM,
            )

    def _close_files(self) -> None:
        if not self._log_file.closed:
            self._log_file.close()
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                self._temporary.cleanup()
                return
            except OSError:
                remaining = deadline - time.monotonic()
                if sys.platform != "win32" or remaining <= 0:
                    raise
                time.sleep(min(remaining, 0.01))

    def _startup_failure(
        self,
        message: str,
        *,
        return_code: int | None = None,
    ) -> TransportError:
        log = self._log_text()
        # Escaping can expand each character up to ten times. Render the whole
        # tail, then keep its end, where the failure is reported.
        rendered = safe_diagnostic(
            log,
            secrets=(self.access_token,),
            maximum_chars=10 * len(log) + 4,
        )
        details: dict[str, object] = {"log": rendered[-_LOG_LIMIT:]}
        if return_code is not None:
            message = f"{message} with code {return_code}"
            details["return_code"] = return_code
        tail = [
            safe_diagnostic(
                line.strip(),
                secrets=(self.access_token,),
                maximum_chars=_LOG_TAIL_LINE_LIMIT,
            )
            for line in log.splitlines()
            if line.strip()
        ][-_LOG_TAIL_LINES:]
        if tail:
            message = f"{message}: {' | '.join(tail)}"
        return TransportError(message, code="server_start_failed", details=details)

    def _log_text(self) -> str:
        try:
            data = self._log_path.read_bytes()
        except OSError:
            return ""
        if len(data) > _LOG_LIMIT:
            # A cut inside marimo's access URL line would leave a token
            # fragment that redaction cannot recognize.
            data = data[-_LOG_LIMIT:].partition(b"\n")[2]
        return data.decode("utf-8", errors="replace")


def _managed_creation_flags() -> int:
    if sys.platform != "win32":
        return 0
    return getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
        subprocess,
        "CREATE_SUSPENDED",
        0x00000004,
    )


def _own_windows_process_tree(
    process: subprocess.Popen[bytes],
) -> _ProcessTreeOwner:
    from marimo_export._remote.windows_job import WindowsJob

    return WindowsJob.create_for_process(process.pid)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream:
        stream.bind(("127.0.0.1", 0))
        return cast(int, stream.getsockname()[1])


def _require_kernel_lifespan_policy(environment: Mapping[str, str]) -> None:
    denylist = {
        name.strip().lower()
        for name in environment.get(_KERNEL_LIFESPAN_DENYLIST_ENV, "").split(",")
        if name.strip()
    }
    if _KERNEL_LIFESPAN_NAME in denylist:
        raise TransportError(
            "the managed marimo kernel policy excludes marimo-export",
            code="server_start_failed",
            details={"environment": _KERNEL_LIFESPAN_DENYLIST_ENV},
        )
    if _KERNEL_LIFESPAN_ALLOWLIST_ENV not in environment:
        return
    allowlist = {
        name.strip().lower()
        for name in environment[_KERNEL_LIFESPAN_ALLOWLIST_ENV].split(",")
        if name.strip()
    }
    if _KERNEL_LIFESPAN_NAME not in allowlist:
        raise TransportError(
            "the managed marimo kernel policy excludes marimo-export",
            code="server_start_failed",
            details={"environment": _KERNEL_LIFESPAN_ALLOWLIST_ENV},
        )


__all__ = ["ManagedServer"]
