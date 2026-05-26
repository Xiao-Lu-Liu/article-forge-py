"""Human input tool: triggers a business-layer wait for user input.

This is not a runtime approval; it is a workflow checkpoint where the
orchestrator explicitly asks the human for a decision, direction, or
correction before proceeding.
"""

from __future__ import annotations

from typing import Any

from app.tools.base import ToolResult


class HumanInputTool:
    """Requests input from the human operator.

    When the model calls this tool, the Run should enter ``WAITING_HUMAN``
    so that the UI can prompt the user and later feed the answer back into
    the session as a new message.
    """

    name = "human_input"

    def execute(self, args: dict[str, Any]) -> ToolResult:
        """Return a placeholder result indicating that human input is needed.

        The real human response is injected later by the orchestrator / UI
        as a user message; this tool call itself never blocks.

        Args:
            args: May contain ``"prompt"`` describing what input is needed.

        Returns:
            ToolResult indicating the request was recorded.
        """
        prompt: str = args.get("prompt", "Human input requested.")
        return ToolResult(
            content=f"Waiting for human input: {prompt}",
        )
