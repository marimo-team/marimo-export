"""Prepare the private notebook directory for an owned host."""

from __future__ import annotations

import ctypes
import errno
import functools
import importlib
import os
import shutil
import stat
import sys
from pathlib import Path
from typing import Any

_OMIT = frozenset({".git", ".hg", ".svn", ".venv", "__marimo__", "__pycache__", "node_modules"})
_NO_CLONE = {errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV, errno.EINVAL, errno.ENOTTY, errno.ENOSYS}


@functools.lru_cache(maxsize=1)
def _clonefile() -> Any:
    return getattr(ctypes.CDLL(None, use_errno=True), "clonefile", None)


def _revision(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns


def _copy_file(source: Path, target: Path) -> None:
    if sys.platform == "darwin":
        clonefile = _clonefile()
        if clonefile is not None:
            # CLONE_NOFOLLOW | CLONE_NOOWNERCOPY
            if clonefile(os.fsencode(source), os.fsencode(target), 3) == 0:
                return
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
                shutil.copyfileobj(reader, writer)
        shutil.copystat(source, target)
        return
    shutil.copy2(source, target, follow_symlinks=False)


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


def copy_notebook(notebook: Path, target: Path) -> Path:
    """Copy the notebook folder and rebase links to files within the copy."""

    source = notebook.parent
    target.mkdir()
    links: list[tuple[Path, Path, bool]] = []

    def visit(directory: Path, destination: Path) -> None:
        original = directory.lstat()
        for path in directory.iterdir():
            output = destination / path.name
            if path.name in _OMIT or path == target.parent:
                continue
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                resolved = path.resolve(strict=True)
                if not resolved.is_relative_to(source):
                    raise ValueError(f"Notebook folder link points outside the copy: {path}")
                links.append((output, target / resolved.relative_to(source), resolved.is_dir()))
            elif stat.S_ISDIR(info.st_mode):
                if (
                    (path / "CACHEDIR.TAG").is_file()
                    or (path / "pyvenv.cfg").is_file()
                    or (path / "conda-meta").is_dir()
                ):
                    continue
                output.mkdir()
                visit(path, output)
            elif stat.S_ISREG(info.st_mode):
                _copy_file(path, output)
                if not stat.S_ISREG(output.lstat().st_mode) or _revision(info) != _revision(
                    path.lstat()
                ):
                    raise OSError(f"Notebook file changed while copying: {path}")
        if _revision(directory.lstat()) != _revision(original):
            raise OSError(f"Notebook folder changed while copying: {directory}")

    visit(source, target)
    for link, destination, is_directory in links:
        if not destination.exists():
            raise ValueError(
                f"Notebook folder link points to an excluded path: {link.relative_to(target)}"
            )
        if os.name == "nt" and is_directory:
            _directory_link(destination, link)
        elif os.name == "nt":
            shutil.copy2(destination, link)
        else:
            link.symlink_to(
                os.path.relpath(destination, link.parent), target_is_directory=is_directory
            )
    state = source / "__marimo__"
    _real_directory(state)
    cache = state / "cache"
    _real_directory(cache)
    (target / "__marimo__").mkdir()
    _directory_link(cache, target / "__marimo__" / "cache")
    return target / notebook.name
