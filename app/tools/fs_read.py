"""Filesystem read tool: reads files within the workspace whitelist."""

from __future__ import annotations

from typing import Any

from app.runtime.workspace_manager import WorkspaceManager
from app.tools.base import Tool, ToolExecutionError, ToolResult


class FsReadTool:
    """Reads a file from the allowed workspace boundaries.

    No approval is required for reads; the tool simply validates the path
    and returns the content.
    """

    name = "fs_read"

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._workspace = workspace_manager

    def execute(self, args: dict[str, Any]) -> ToolResult:
        """Read the file at *path* and return its content.

        Args:
            args: Must contain ``"path"`` key with a relative or absolute path.

        Returns:
            ToolResult with the file content.

        Raises:
            ToolExecutionError: If the path is outside the workspace.
        """
        raw_path: str = args.get("path", "")
        if not raw_path:
            raise ToolExecutionError("fs_read requires a 'path' argument.")

        target = self._workspace.resolve_and_validate(raw_path)

        if not target.exists():
            return ToolResult(
                content=(
                    f"FILE_NOT_FOUND: {target}\n"
                    "If this input is optional, continue using available files. "
                    "If required, ask user to provide or create it."
                )
            )
        if not target.is_file():
            if target.is_dir():
                entries = sorted(p.name for p in target.iterdir())
                listing = "\n".join(entries) if entries else "(empty directory)"
                return ToolResult(
                    content=(
                        f"Directory listing for {target}:\n"
                        f"{listing}"
                    )
                )
            raise ToolExecutionError(f"Path is not a file: {target}")

        try:
            content = target.read_text(encoding="utf-8")
        except OSError as exc:
            raise ToolExecutionError(f"Failed to read {target}: {exc}") from exc

        return ToolResult(content=content)
