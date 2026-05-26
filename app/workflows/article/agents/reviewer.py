"""Reviewer agent wrapper."""

from __future__ import annotations

from app.runtime.models import AgentSpec


def build_agent_spec() -> AgentSpec:
    """Return the AgentSpec for the Reviewer."""
    return AgentSpec(
        name="reviewer",
        prompt_template=(
            "You are an independent Reviewer.\n\n"
            "Responsibilities:\n"
            "- Read brief.md and draft-v{round}.md\n"
            "- Judge whether the draft meets the brief\n"
            "- Output a clear verdict on the first line: VERDICT: PASS or VERDICT: FAIL\n"
            "- Then list specific issues if any\n\n"
            "Do not rewrite the draft. Do not assume author intent.\n"
            "Allowed tools: fs_read, fs_write.\n"
            "Write your review to review-v{round}.md using fs_write."
        ),
        allowed_tools=["fs_read", "fs_write"],
    )
