"""Prepare the private notebook directory for an owned host."""

from __future__ import annotations

import ctypes
import errno
import fnmatch
import functools
import importlib
import os
import shutil
import stat
import sys
import tempfile
from collections.abc import Collection, Iterator
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal

_OMIT = frozenset({".git", ".hg", ".svn", "__marimo__", "__pycache__", "node_modules"})
_REFUSED = {errno.EACCES, errno.EPERM, errno.EROFS}
_NO_CLONE = {errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV, errno.EINVAL, errno.ENOTTY, errno.ENOSYS}


@functools.lru_cache(maxsize=1)
def _clonefile() -> Any:
    return getattr(ctypes.CDLL(None, use_errno=True), "clonefile", None)


def _revision(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns


class CopyLimitError(ValueError):
    """The physical copies required for a notebook exceed the configured byte limit."""

    def __init__(self, path: Path, *, size: int, limit: int) -> None:
        self.path = path
        self.size = size
        self.limit = limit
        super().__init__(
            f"Copying {path} requires at least {size} bytes. The copy limit is {limit}."
        )


def _clone(source: Path, target: Path) -> bool:
    if sys.platform == "darwin":
        clonefile = _clonefile()
        if clonefile is not None:
            # CLONE_NOFOLLOW | CLONE_NOOWNERCOPY
            if clonefile(os.fsencode(source), os.fsencode(target), 3) == 0:
                return True
            code = ctypes.get_errno()
            if code not in _NO_CLONE:
                raise OSError(code, os.strerror(code), str(source))
    if sys.platform.startswith("linux"):
        import fcntl

        with source.open("rb") as reader, target.open("xb") as writer:
            try:
                fcntl.ioctl(writer.fileno(), getattr(fcntl, "FICLONE", 0x40049409), reader.fileno())
            except OSError as error:
                if error.errno not in _NO_CLONE:
                    raise
            else:
                shutil.copystat(source, target)
                return True
        target.unlink()
    return False


def _directory_link(source: Path, target: Path) -> None:
    if os.name == "nt":
        importlib.import_module("_winapi").CreateJunction(str(source), str(target))
    else:
        target.symlink_to(source, target_is_directory=True)


def _real_directory(path: Path) -> None:
    path.mkdir(exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"Shared marimo cache must reside in a regular directory: {path}")


def _notebook_state(directory: Path, prefix: Path | None) -> Path:
    if prefix is not None:
        # marimo mirrors the absolute notebook directory under the prefix.
        directory = prefix.joinpath(*directory.parts[1:])
        directory.mkdir(parents=True, exist_ok=True)
    return directory / "__marimo__"


def link_cache(
    source: Path,
    target: Path,
    source_prefix: Path | None = None,
    target_prefix: Path | None = None,
) -> None:
    """Link a private notebook directory's computation cache to the author's cache.

    When the author's folder refuses the cache directory, the private
    directory keeps its own cache.
    """
    try:
        state = _notebook_state(source, source_prefix)
        _real_directory(state)
        _real_directory(state / "cache")
    except OSError as error:
        if error.errno in _REFUSED:
            return
        raise
    private = _notebook_state(target, target_prefix)
    _real_directory(private)
    _directory_link(state / "cache", private / "cache")


def _patterns(exclude: Collection[str]) -> tuple[tuple[str, ...], ...]:
    if isinstance(exclude, str):
        raise TypeError("exclude must be a collection of project-relative glob patterns.")
    patterns = []
    for pattern in exclude:
        if not isinstance(pattern, str):
            raise TypeError("Each exclusion pattern must be a string.")
        parts = PurePosixPath(pattern).parts
        if not parts or PureWindowsPath(pattern).anchor or "\\" in pattern or ".." in parts:
            raise ValueError(f"Expected a project-relative glob with '/' separators: {pattern!r}")
        patterns.append(parts if "/" in pattern else ("**", *parts))
    return tuple(patterns)


def _matches(parts: tuple[str, ...], pattern: tuple[str, ...]) -> bool:
    if len(pattern) == 2 and pattern[0] == "**":
        return fnmatch.fnmatchcase(parts[-1], pattern[1])

    @functools.cache
    def match(i: int, j: int) -> bool:
        if j == len(pattern):
            return i == len(parts)
        if pattern[j] == "**":
            return match(i, j + 1) or (i < len(parts) and match(i + 1, j))
        return i < len(parts) and fnmatch.fnmatchcase(parts[i], pattern[j]) and match(i + 1, j + 1)

    return match(0, 0)


Placement = Literal["directory", "file", "link", "environment"]


def _entries(
    root: Path, skip: Path, patterns: tuple[tuple[str, ...], ...]
) -> Iterator[tuple[Path, os.stat_result, Placement]]:
    def visit(directory: Path) -> Iterator[tuple[Path, os.stat_result, Placement]]:
        original = directory.lstat()
        for path in directory.iterdir():
            if path.name in _OMIT or path == skip:
                continue
            parts = path.relative_to(root).parts
            if any(_matches(parts, pattern) for pattern in patterns):
                continue
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                yield path, info, "link"
            elif stat.S_ISDIR(info.st_mode):
                if (path / "pyvenv.cfg").is_file() or (path / "conda-meta").is_dir():
                    yield path, info, "environment"
                elif not (path / "CACHEDIR.TAG").is_file():
                    yield path, info, "directory"
                    yield from visit(path)
            elif stat.S_ISREG(info.st_mode):
                yield path, info, "file"
                if _revision(info) != _revision(path.lstat()):
                    raise OSError(f"Notebook file changed while copying: {path}")
        if _revision(directory.lstat()) != _revision(original):
            raise OSError(f"Notebook folder changed while copying: {directory}")

    yield from visit(root)


def _root(project: Path, patterns: tuple[tuple[str, ...], ...]) -> Path:
    if project.is_symlink() or not (project.is_file() or project.is_dir()):
        raise ValueError(f"Expected a project directory or a regular notebook file: {project}")
    if project.is_dir():
        return project
    if project.name in _OMIT or any(_matches((project.name,), pattern) for pattern in patterns):
        raise ValueError(f"The notebook {project.name!r} is excluded from its project copy.")
    return project.parent


def _charge(root: Path, size: int, limit: int | None) -> int:
    if limit is not None and size > limit:
        raise CopyLimitError(root, size=size, limit=limit)
    return size


def measure_copy(
    project: str | Path, *, exclude: Collection[str] = (), limit: int | None = None
) -> int:
    """Return the bytes a private copy requires on the host temporary filesystem.

    Probe clone support for each regular file. Links, environments and clones
    consume zero bytes. Raise CopyLimitError when the running total exceeds limit.
    """
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError("limit must be a nonnegative byte count.")
    patterns = _patterns(exclude)
    root = _root(Path(project).expanduser().absolute(), patterns).resolve(strict=True)
    total = 0
    with tempfile.TemporaryDirectory(prefix="marimo-export-measure-") as scratch:
        directory = Path(scratch).resolve()
        probe = directory / "clone"
        for path, info, placement in _entries(root, directory, patterns):
            if placement != "file":
                continue
            if _clone(path, probe):
                probe.unlink()
            else:
                total = _charge(root, total + info.st_size, limit)
    return total


def _copy_link(path: Path, output: Path, source: Path, target: Path, info: os.stat_result) -> None:
    raw = os.readlink(path)
    if os.name == "nt":
        # readlink returns the Windows substitution path for a junction or symlink.
        raw = "\\\\" + raw[8:] if raw.startswith("\\\\?\\UNC\\") else raw.removeprefix("\\\\?\\")
    link = Path(raw)
    if link.is_absolute() or ".." in link.parts:
        authored = path.parent / link
        # Resolve the parent before interpreting a trailing "..", which may
        # traverse a symlink. Keep the last component if it is itself a link.
        referent = Path(os.path.normpath(authored.parent.resolve() / authored.name))
        if referent.is_relative_to(source):
            link = Path(os.path.relpath(target / referent.relative_to(source), output.parent))
        else:
            link = authored
    if os.name == "nt" and getattr(info, "st_reparse_tag", None) == stat.IO_REPARSE_TAG_MOUNT_POINT:
        _directory_link((output.parent / link).absolute(), output)
    else:
        directory = bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_DIRECTORY)
        output.symlink_to(link, target_is_directory=directory)


def copy_notebook(
    notebook: Path,
    target: Path,
    copy_limit: int | None = None,
    exclude: Collection[str] = (),
    *,
    share_cache: bool = True,
) -> Path:
    """Copy a notebook project into target and return the served file or directory."""
    patterns = _patterns(exclude)
    source = _root(notebook, patterns)
    target.mkdir()
    skip = target if target.parent == source else target.parent
    copied_bytes = 0
    for path, info, placement in _entries(source, skip, patterns):
        output = target / path.relative_to(source)
        if placement == "directory":
            output.mkdir()
        elif placement == "environment":
            _directory_link(path, output)
        elif placement == "link":
            _copy_link(path, output, source, target, info)
        elif not _clone(path, output):
            with path.open("rb") as reader:
                size = os.fstat(reader.fileno()).st_size
                copied_bytes = _charge(source, copied_bytes + size, copy_limit)
                with output.open("xb") as writer:
                    remaining = size
                    while remaining:
                        block = reader.read(min(remaining, 1024 * 1024))
                        if not block:
                            raise OSError(f"Notebook file changed while copying: {path}")
                        writer.write(block)
                        remaining -= len(block)
            shutil.copystat(path, output, follow_symlinks=False)
        if placement == "file" and not stat.S_ISREG(output.lstat().st_mode):
            raise OSError(f"Notebook file changed while copying: {path}")
    if share_cache:
        link_cache(source, target)
    return target if notebook == source else target / notebook.name
