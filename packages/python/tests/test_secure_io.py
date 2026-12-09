from __future__ import annotations

import os
from pathlib import Path

import pytest
from marimo_export._secure_io import (
    SecureFileSizeError,
    SecureReadError,
    SecureReadLimitError,
    read_relative_file,
)


def test_read_relative_file_checks_size_and_budget(tmp_path: Path) -> None:
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "file").write_bytes(b"payload")

    assert (
        read_relative_file(tmp_path, ("media", "file"), expected_size=7, max_bytes=7) == b"payload"
    )
    with pytest.raises(SecureReadLimitError):
        read_relative_file(tmp_path, ("media", "file"), max_bytes=6)
    with pytest.raises(SecureFileSizeError):
        read_relative_file(tmp_path, ("media", "file"), expected_size=6, max_bytes=7)


@pytest.mark.parametrize("component", ("", ".", "..", "a/b", "a\\b", "\x00"))
def test_read_relative_file_rejects_invalid_components(tmp_path: Path, component: str) -> None:
    with pytest.raises(ValueError):
        read_relative_file(tmp_path, ("media", component), max_bytes=7)


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX symlinks")
def test_read_relative_file_rejects_symlinked_directories_and_files(tmp_path: Path) -> None:
    root = tmp_path / "recording"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file").write_bytes(b"payload")
    (root / "media").symlink_to(outside, target_is_directory=True)
    with pytest.raises(SecureReadError):
        read_relative_file(root, ("media", "file"), max_bytes=7)
    (root / "media").unlink()
    (root / "media").mkdir()
    (root / "media" / "file").symlink_to(outside / "file")
    with pytest.raises(SecureReadError):
        read_relative_file(root, ("media", "file"), max_bytes=7)
