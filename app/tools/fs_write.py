"""Filesystem write tool: writes files after approval.

The tool is designed so that **no filesystem mutation occurs** before
approval. On the first call it raises `ApprovalRequiredError`. After the
user approves, the caller re-invokes `execute` and the write proceeds.
"""

from __future__ import annotations

from typing import Any

from app.runtime.workspace_manager import WorkspaceManager
from app.tools.base import (
    ApprovalRequiredError,
    Tool,
    ToolExecutionError,
    ToolResult,
)


class FsWriteTool:
    """Writes a file within the workspace whitelist.

    Responsibilities:
    - Validate path boundaries before any write.
    - Raise `ApprovalRequiredError` on the first call (pre-mutation).
    - Perform the actual write on subsequent calls after approval.

    Not responsible for:
    - Approval UI or persistence (ApprovalService).
    """

    name = "fs_write"

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._workspace = workspace_manager

    def execute(self, args: dict[str, Any]) -> ToolResult:
        """Write *content* to *path*.

        Args:
            args: Must contain ``"path"`` and ``"content"`` keys.

        Returns:
            ToolResult confirming the write.

        Raises:
            ApprovalRequiredError: Always on the first call, before any write.
            ToolExecutionError: If the path is outside the workspace.
        """
        raw_path: str = args.get("path", "")
        content: str = args.get("content", "")
        if not raw_path:
            raise ToolExecutionError("fs_write requires a 'path' argument.")

        # Validate path before any mutation.
        target = self._workspace.resolve_and_validate(raw_path)

        # By design we raise ApprovalRequiredError BEFORE writing.
        # The caller (RunEngine) catches this and routes to ApprovalService.
        # Use the original *relative* path as the cache key so that the
        # always-allow lookup (which sees the raw ToolCall arguments) matches.
        raise ApprovalRequiredError(
            scope="fs_write",
            title=f"Write file: {target.name}",
            reason=f"Agent wants to write to {target}",
            payload={
                "path": raw_path,
                "content": content,
                "content_preview": content[:200],
            },
        )

    def execute_approved(self, args: dict[str, Any]) -> ToolResult:
        """Perform the actual write after approval has been granted.

        This method must be called only when the caller has already ensured
        that approval exists. It does NOT raise ApprovalRequiredError.
        """
        raw_path: str = args.get("path", "")
        content: str = args.get("content", "")
        if not raw_path:
            raise ToolExecutionError("fs_write requires a 'path' argument.")

        target = self._workspace.resolve_and_validate(raw_path)

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        except OSError as exc:
            raise ToolExecutionError(f"Failed to write {target}: {exc}") from exc

        return ToolResult(content=f"File written successfully: {target}")
