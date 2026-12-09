"""Discover live local hosts through their private host v1 records."""

from __future__ import annotations

import os
import stat
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import msgspec


@dataclass(frozen=True, slots=True)
class HostRecord:
    """Connection details from a trusted discovery file owned by a running host."""

    id: str
    name: str
    url: str
    token: str = field(repr=False)
    pid: int
    started_at: datetime


class _Process(msgspec.Struct):
    pid: int
    started_at: datetime


class _Header(msgspec.Struct):
    version: int
    process: _Process


class _Record(_Header):
    name: str
    url: str
    token: str


def hosts_directory(environment: Mapping[str, str] | None = None) -> Path:
    """marimo's `hosts-v1` directory for a process with `environment`.

    It resolves `XDG_STATE_HOME` and `HOME`, or `USERPROFILE` on Windows,
    from `environment`, or from this process's environment when None.
    """
    env = os.environ if environment is None else environment
    if os.name == "posix":
        import pwd

        state_home = env.get("XDG_STATE_HOME", "")
        if state_home.strip():
            state = Path(state_home)
        else:
            home = env.get("HOME")
            if not home:
                try:
                    home = pwd.getpwuid(os.getuid()).pw_dir
                except KeyError:
                    home = "/tmp"
            state = Path(home) / ".local" / "state"
        return state / "marimo" / "hosts-v1"
    windows = {key.upper(): value for key, value in env.items()}
    home = windows.get("USERPROFILE") or windows.get("HOMEDRIVE", "") + windows.get("HOMEPATH", "")
    return Path(home or "/tmp") / ".marimo" / "hosts-v1"


def _private(info: os.stat_result) -> bool:
    return os.name != "posix" or (info.st_uid == os.getuid() and info.st_mode & 0o077 == 0)


def _read(path: Path) -> bytes | None:
    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or not _private(before):
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            current = os.fstat(stream.fileno())
            if not os.path.samestat(before, current) or not _private(current):
                return None
            data = stream.read(65537)
        if len(data) > 65536:
            return None
        return data
    except OSError:
        return None


def _files(directory: Path) -> Iterator[tuple[Path, bytes]]:
    try:
        original = directory.lstat()
        if not stat.S_ISDIR(original.st_mode) or not _private(original):
            return
        for path in sorted(directory.glob("*.json")):
            data = _read(path)
            current = directory.lstat()
            if not os.path.samestat(original, current) or not _private(current):
                return
            if data is not None:
                yield path, data
    except OSError:
        return


def _headers(
    directory: Path, pids: Collection[int] | None
) -> Iterator[tuple[Path, bytes, _Header]]:
    import psutil

    for path, data in _files(directory):
        try:
            header = msgspec.json.decode(data, type=_Header)
            process = header.process
            if process.pid < 1 or process.started_at.tzinfo is None:
                continue
            if pids is not None and process.pid not in pids:
                continue
            running = psutil.Process(process.pid)
            if (
                running.status() == psutil.STATUS_ZOMBIE
                or abs(running.create_time() - process.started_at.timestamp()) >= 1
            ):
                continue
            yield path, data, header
        except (OSError, psutil.Error, ValueError, OverflowError, msgspec.DecodeError):
            continue


def _require_v1(header: _Header) -> None:
    from ._client import HostError

    if header.version != 1:
        raise HostError(
            "unsupported-protocol",
            f"The owned host published protocol version {header.version}. "
            "Expected host protocol v1.",
        )


def _records(directory: Path, pids: Collection[int] | None = None) -> Iterator[HostRecord]:
    for path, data, header in _headers(directory, pids):
        if pids is not None:
            _require_v1(header)
        if header.version != 1:
            continue
        try:
            record = msgspec.json.decode(data, type=_Record)
            url = urlsplit(record.url)
            if (
                url.scheme != "http"
                or url.hostname not in {"127.0.0.1", "::1"}
                or any(c.isspace() or not c.isprintable() for c in record.url)
                or "\\" in record.url
                or url.port == 0
                or url.username is not None
                or url.password is not None
                or url.query
                or url.fragment
                or not url.path.rstrip("/").endswith("/api/marimo/v1")
                or not record.token
                or not record.token.isascii()
                or not record.token.isprintable()
            ):
                continue
            yield HostRecord(
                path.stem,
                record.name,
                record.url,
                record.token,
                header.process.pid,
                header.process.started_at,
            )
        except (ValueError, msgspec.DecodeError):
            continue


def owned_records(directory: Path, pids: Collection[int]) -> Iterator[HostRecord]:
    yield from _records(directory, pids=pids)
    # A future host may keep its incompatible records in a separate directory.
    # Inspect the process/version header only, never accept its credentials.
    for sibling in directory.parent.glob("hosts-v*"):
        suffix = sibling.name.removeprefix("hosts-v")
        if sibling != directory and suffix.isascii() and suffix.isdigit():
            for _, _, header in _headers(sibling, pids):
                _require_v1(header)


def discover_hosts(
    *, directory: Path | None = None, environment: Mapping[str, str] | None = None
) -> tuple[HostRecord, ...]:
    """Read validated host records in marimo's hosts-v1 directory or in `directory`.

    `environment` resolves marimo's state directory from its `XDG_STATE_HOME`
    and `HOME`, or `USERPROFILE` on Windows, in place of this process's
    environment.
    """

    if directory is not None and environment is not None:
        raise ValueError("Pass either directory or environment.")
    return tuple(_records(hosts_directory(environment) if directory is None else directory))
