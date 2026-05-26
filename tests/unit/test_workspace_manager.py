"""Unit tests for WorkspaceManager path boundary enforcement."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.runtime.workspace_manager import WorkspaceManager
from app.tools.base import ToolExecutionError


class TestWorkspaceManagerBasics:
    """Pin: WorkspaceManager resolves and validates paths correctly."""

    def test_resolve_relative_path(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        resolved = wm.resolve_and_validate("subdir/file.txt")
        assert resolved == (tmp_path / "subdir" / "file.txt").resolve()

    def test_resolve_same_base_dir(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        resolved = wm.resolve_and_validate(".")
        assert resolved == tmp_path.resolve()

    def test_blocks_directory_traversal(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path / "workspace")
        with pytest.raises(ToolExecutionError):
            wm.resolve_and_validate("../../outside.txt")

    def test_blocks_absolute_outside_path(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        with pytest.raises(ToolExecutionError):
            wm.resolve_and_validate("/etc/passwd")

    def test_allows_multiple_allowed_paths(self, tmp_path: Path) -> None:
        allowed_a = tmp_path / "a"
        allowed_b = tmp_path / "b"
        allowed_a.mkdir()
        allowed_b.mkdir()
        wm = WorkspaceManager(
            base_dir=allowed_a,
            allowed_paths=[allowed_a, allowed_b],
        )
        # Path relative to base_dir (allowed_a) stays inside allowed_a.
        assert wm.resolve_and_validate("in_a.txt") == (allowed_a / "in_a.txt").resolve()
        # Path traversing to allowed_b is permitted because allowed_b is in the whitelist.
        assert wm.resolve_and_validate("../b/in_b.txt") == (allowed_b / "in_b.txt").resolve()

    def test_blocks_path_outside_all_allowed(self, tmp_path: Path) -> None:
        allowed_a = tmp_path / "a"
        allowed_b = tmp_path / "b"
        wm = WorkspaceManager(
            base_dir=allowed_a,
            allowed_paths=[allowed_a, allowed_b],
        )
        with pytest.raises(ToolExecutionError):
            wm.resolve_and_validate("../outside.txt")


class TestWorkspaceManagerReadWriteChecks:
    """Pin: is_readable / is_writable respect boundaries."""

    def test_is_readable_inside(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        assert wm.is_readable(tmp_path / "file.txt") is True

    def test_is_readable_outside(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path / "workspace")
        assert wm.is_readable(tmp_path / "outside.txt") is False

    def test_is_writable_matches_readable(self, tmp_path: Path) -> None:
        wm = WorkspaceManager(base_dir=tmp_path)
        inside = tmp_path / "file.txt"
        outside = Path("/etc/passwd")
        assert wm.is_writable(inside) == wm.is_readable(inside)
        assert wm.is_writable(outside) == wm.is_readable(outside)
