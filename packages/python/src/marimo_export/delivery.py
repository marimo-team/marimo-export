"""Stage and atomically publish complete notebook recording directories."""

from __future__ import annotations

import os
import shutil
import stat
import weakref
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

from marimo_export._directory import (
    DirectoryTarget,
    DirectoryTransactionError,
    commit_directory,
    new_staging_directory,
    preflight_directory,
)
from marimo_export._directory import sync_directory as _sync_directory
from marimo_export.errors import DeliveryError


@dataclass(frozen=True, slots=True)
class DeliveryWarning:
    code: str
    message: str
    details: dict[str, str]


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    """Published directory and any subsequent filesystem warnings."""

    path: Path
    files: int
    warnings: tuple[DeliveryWarning, ...] = ()


def _verified_file_count(root: Path) -> int:
    files = 0
    for candidate in root.rglob("*"):
        details = candidate.lstat()
        if stat.S_ISLNK(details.st_mode):
            raise DeliveryError(
                "delivery staging contains a symbolic link",
                code="export_commit_failed",
            )
        if stat.S_ISDIR(details.st_mode):
            continue
        if not stat.S_ISREG(details.st_mode):
            raise DeliveryError(
                "delivery staging contains a special file",
                code="export_commit_failed",
            )
        files += 1
    return files


class StagedDelivery:
    """One owned staging directory for an application-level delivery."""

    __slots__ = (
        "__weakref__",
        "_closed",
        "_finalizer",
        "_lock",
        "_path",
        "_target",
    )
    _closed: bool
    _finalizer: weakref.finalize
    _lock: RLock
    _path: Path
    _target: DirectoryTarget

    def __init__(self) -> None:
        raise TypeError("StagedDelivery values are returned by stage()")

    @classmethod
    def _create(cls, target: DirectoryTarget, path: Path) -> StagedDelivery:
        self = object.__new__(cls)
        self._target = target
        self._path = path
        self._lock = RLock()
        self._closed = False
        self._finalizer = weakref.finalize(self, shutil.rmtree, path, ignore_errors=True)
        return self

    @property
    def path(self) -> Path:
        """Return the writable outer staging directory."""

        with self._lock:
            self._require_open()
            return self._path

    def commit(self, *, guard: Callable[[], None] | None = None) -> DeliveryResult:
        """Publish this staging tree if the destination still matches preflight."""

        with self._lock:
            self._require_open()
            try:
                files = _verified_file_count(self._path)
                if guard is not None:
                    guard()
                retired = commit_directory(
                    self._path,
                    self._target,
                    retain_replaced=True,
                )
            except DirectoryTransactionError as error:
                raise DeliveryError(
                    str(error),
                    code=error.code,
                ) from error
            except OSError as error:
                raise DeliveryError(
                    f"delivery commit failed: {error}",
                    code="export_commit_failed",
                ) from error
            self._closed = True
            self._finalizer.detach()
            warnings: list[DeliveryWarning] = []
            try:
                _sync_directory(self._target.path.parent)
            except OSError:
                warnings.append(
                    DeliveryWarning(
                        code="export_parent_sync_failed",
                        message=(
                            "The delivery is visible, but its directory entry was not synced."
                        ),
                        details={"path": str(self._target.path)},
                    )
                )
            if retired is not None:
                try:
                    shutil.rmtree(retired)
                except OSError:
                    warnings.append(
                        DeliveryWarning(
                            code="retired_destination_cleanup_failed",
                            message="The previous delivery remains beside the destination.",
                            details={"path": str(retired)},
                        )
                    )
            return DeliveryResult(
                path=self._target.path,
                files=files,
                warnings=tuple(warnings),
            )

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._finalizer.alive:
                self._finalizer()

    def __enter__(self) -> StagedDelivery:
        with self._lock:
            self._require_open()
            return self

    def __exit__(self, *_error: object) -> None:
        self.close()

    def _require_open(self) -> None:
        if self._closed:
            raise RuntimeError("The staged delivery is closed.")


def preflight_recording_destination(
    destination: str | os.PathLike[str],
    *,
    replace: bool,
    sources: Iterable[Path] = (),
) -> DirectoryTarget:
    """Validate the recording target before any notebook code runs."""
    try:
        resolved = Path(destination).expanduser().resolve()
        if any(source.resolve().is_relative_to(resolved) for source in sources):
            raise DeliveryError(
                "The recording destination contains its source notebook.",
                code="destination_invalid",
            )
        return preflight_directory(destination, replace=replace)
    except DirectoryTransactionError as error:
        raise DeliveryError(str(error), code=error.code) from error
    except OSError as error:
        raise DeliveryError(
            f"Could not inspect the recording destination: {error}", code="export_commit_failed"
        ) from error


def stage(
    destination: str | os.PathLike[str],
    *,
    replace: bool = False,
    sources: Iterable[Path] = (),
) -> StagedDelivery:
    """Preflight a destination and return its owned sibling staging directory."""

    try:
        target = preflight_recording_destination(destination, replace=replace, sources=sources)
        path = new_staging_directory(target.path)
    except DirectoryTransactionError as error:
        raise DeliveryError(str(error), code=error.code) from error
    except OSError as error:
        raise DeliveryError(
            f"delivery staging failed: {error}",
            code="export_commit_failed",
        ) from error
    return StagedDelivery._create(target, path)


__all__ = ["DeliveryResult", "DeliveryWarning", "StagedDelivery", "stage"]
