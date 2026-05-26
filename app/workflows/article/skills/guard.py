"""SkillGuard: validates skill availability and stage compatibility.

On any failure returns a SkillResolutionResult with a fallback_reason.
"""

from __future__ import annotations

from pathlib import Path

from app.workflows.article.skills.models import SkillMeta, SkillResolutionResult
from app.workflows.article.skills.registry import SkillRegistry


class SkillGuard:
    """Validates whether a skill can be used for a given stage.

    Responsibilities:
    - Check the skill exists in the registry.
    - Check the stage is in the skill's allowed_stages list.
    - Verify the skill file is still readable on disk.

    Not responsible for:
    - Prompt composition (PromptComposer).
    - Event emission (SkillService).
    """

    def __init__(self, registry: SkillRegistry) -> None:
        self._registry = registry

    def resolve(self, stage: str, skill_id: str) -> SkillResolutionResult:
        """Attempt to resolve a skill for the given stage.

        Returns SkillResolutionResult with ``resolved=True`` only when the
        skill exists, the stage is allowed, and the file is readable.
        """
        if not skill_id:
            return SkillResolutionResult(
                resolved=False,
                fallback_reason="No skill_id provided.",
            )

        meta = self._registry.get_skill(skill_id)
        if meta is None:
            return SkillResolutionResult(
                resolved=False,
                skill_id=skill_id,
                fallback_reason=f"Skill '{skill_id}' not found in registry.",
            )

        if stage not in meta.allowed_stages:
            return SkillResolutionResult(
                resolved=False,
                skill_id=skill_id,
                fallback_reason=(
                    f"Skill '{skill_id}' does not allow stage '{stage}'. "
                    f"Allowed: {meta.allowed_stages}."
                ),
            )

        path = Path(meta.path)
        try:
            skill_prompt = path.read_text(encoding="utf-8")
        except OSError as exc:
            return SkillResolutionResult(
                resolved=False,
                skill_id=skill_id,
                fallback_reason=f"Failed to read skill file for '{skill_id}': {exc}",
            )

        # Strip YAML frontmatter if present, leaving only the instruction body
        if skill_prompt.startswith("---"):
            parts = skill_prompt.split("---", 2)
            if len(parts) >= 3:
                skill_prompt = parts[2].strip()

        return SkillResolutionResult(
            resolved=True,
            skill_id=skill_id,
            skill_prompt=skill_prompt,
            fallback_reason=None,
        )
