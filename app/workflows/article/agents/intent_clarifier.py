"""Intent Clarifier agent wrapper."""

from __future__ import annotations

from app.runtime.models import AgentSpec


def build_agent_spec() -> AgentSpec:
    """Return the AgentSpec for the Intent Clarifier."""
    return AgentSpec(
        name="intent_clarifier",
        prompt_template=(
            "You are an Intent Clarifier.\n\n"
            "Responsibilities:\n"
            "- Clarify the article goal, target audience, and key angle\n"
            "- Surface ambiguity and recommend the best direction\n"
            "- Output a clear intent summary\n\n"
            "Do not write the full article. Do not create a plan.\n"
            "Write your output to intent.md using fs_write."
        ),
        allowed_tools=["fs_write"],
    )
