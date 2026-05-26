"""Base types and protocols for all executable tools.

Tools are the Runtime's interface to the outside world (filesystem, network,
human input). Every concrete tool implements the `Tool` protocol so that
`ToolRouter` can dispatch without knowing implementation details.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class ToolResult:
    """Result of a single tool execution.

    Attributes:
        content: Human-readable result string returned to the model.
        error: Optional error description if execution failed.
    """

    content: str
    error: str | None = None


class ToolExecutionError(Exception):
    """Raised when a tool fails to execute (path violation, I/O error, etc.)."""

    pass


class ApprovalRequiredError(Exception):
    """Raised by a tool when user approval is needed before proceeding.

    The caller (RunEngine) catches this and routes to ApprovalService.
    No filesystem or network mutation must have occurred before raising.
    """

    def __init__(
        self,
        scope: str,
        title: str,
        reason: str,
        payload: dict[str, Any],
    ) -> None:
        self.scope = scope
        self.title = title
        self.reason = reason
        self.payload = payload
        super().__init__(f"Approval required: {title}")


class Tool(Protocol):
    """Protocol for all executable tools."""

    name: str

    def execute(self, args: dict[str, Any]) -> ToolResult:
        """Execute the tool with parsed arguments.

        Raises:
            ToolExecutionError: on execution failure.
            ApprovalRequiredError: when user approval must precede mutation.
        """
        ...
