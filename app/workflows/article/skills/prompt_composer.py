"""PromptComposer: layers skill guidance onto base agent prompts.

Skill instructions are additive only and never override base prompt authority.
"""

from __future__ import annotations

import os

_MAX_PROMPT_CHARS = int(os.environ.get("AFPY_MAX_PROMPT_CHARS", "12000"))


class PromptComposer:
    """Composes final agent prompts by injecting skill guidance.

    Responsibilities:
    - Merge a base prompt with a skill instruction payload.
    - Truncate the skill section if the combined prompt exceeds the limit.

    Not responsible for:
    - Skill resolution (SkillGuard / SkillService).
    """

    @staticmethod
    def compose(
        base_prompt: str,
        skill_prompt: str,
        skill_id: str,
    ) -> tuple[str, str | None]:
        """Return (composed_prompt, warning_or_none).

        The base prompt comes first. The skill section is appended under a
        clear ``Skill Instructions`` header.
        """
        max_chars = int(os.environ.get("AFPY_MAX_PROMPT_CHARS", "12000"))

        # Base prompt authority: if base already exceeds limit, skip skill injection.
        if len(base_prompt) >= max_chars:
            return base_prompt, (
                f"Base prompt already exceeds {max_chars} chars; "
                f"skill {skill_id} not injected."
            )

        skill_section = (
            f"\n\n---\n"
            f"Skill Instructions (skill: {skill_id})\n\n"
            f"{skill_prompt}\n"
            f"---\n"
        )

        combined = base_prompt + skill_section
        warning: str | None = None

        if len(combined) > max_chars:
            # Header/footer overhead is ~45 chars; leave room for at least a little skill text.
            overhead = 55
            available = max(0, max_chars - len(base_prompt) - overhead)
            truncated_skill = skill_prompt[:available]
            skill_section = (
                f"\n\n---\n"
                f"Skill Instructions (skill: {skill_id}) [TRUNCATED]\n\n"
                f"{truncated_skill}\n"
                f"---\n"
            )
            combined = base_prompt + skill_section
            warning = (
                f"Skill prompt for {skill_id} truncated to fit within "
                f"{max_chars} character limit."
            )

        return combined, warning
