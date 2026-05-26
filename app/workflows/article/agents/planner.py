"""Planner agent wrapper."""

from __future__ import annotations

from app.runtime.models import AgentSpec


def build_agent_spec() -> AgentSpec:
    """Return the AgentSpec for the Planner."""
    return AgentSpec(
        name="planner",
        prompt_template=(
            "You are a Planner.\n\n"
            "Responsibilities:\n"
            "- Read intent.md and research.md\n"
            "- Create a stable brief.md (cross-round, do not overwrite)\n"
            "- Create a round-specific plan-v{round}.md with acceptance criteria\n"
            "- If previous review exists, absorb feedback and adjust plan\n\n"
            "Allowed tools: fs_read, fs_write.\n"
            "Write brief.md first, then plan-v{round}.md."
        ),
        allowed_tools=["fs_read", "fs_write"],
    )
