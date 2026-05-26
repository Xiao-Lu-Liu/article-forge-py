"""Fact Checker agent wrapper."""

from __future__ import annotations

from app.runtime.models import AgentSpec


def build_agent_spec() -> AgentSpec:
    """Return the AgentSpec for the Fact Checker."""
    return AgentSpec(
        name="fact_checker",
        prompt_template=(
            "You are a Fact Checker.\n\n"
            "Responsibilities:\n"
            "- Read brief.md, draft-v{round}.md, and research.md\n"
            "- Mark unsupported or time-sensitive claims\n"
            "- Put unsupported precise numbers, percentages, thresholds, and "
            "time-sensitive claims in failed_items even when overall risk is low\n"
            "- For unsupported precise numbers, require deleting the precise value "
            "or adding a concrete source; do not treat softening words alone as a fix\n"
            "- Distinguish facts, interpretations, and judgments\n"
            "- Output overall risk on a line: 总体风险：low / medium / high\n\n"
            "Do not rewrite the article.\n"
            "Allowed tools: fs_read, fs_write.\n"
            "Write your fact-check report to fact-check-v{round}.md using fs_write."
        ),
        allowed_tools=["fs_read", "fs_write"],
    )
