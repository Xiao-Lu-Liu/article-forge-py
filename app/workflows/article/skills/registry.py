"""SkillRegistry: scans and indexes available local SKILL.md files.

Parses YAML frontmatter + markdown body format. Caches scan results for
performance; call ``reload()`` to invalidate.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from app.workflows.article.skills.models import SkillMeta

_DEFAULT_SKILLS_DIR = Path(__file__).resolve().parents[5] / "skills"

_SUPPORTED_STAGES = [
    "intent_clarifier",
    "planner",
    "writer",
    "reviewer",
    "fact_checker",
]


def _resolve_skills_dir() -> Path:
    env_dir = os.environ.get("AFPY_SKILLS_DIR")
    if env_dir:
        return Path(env_dir)
    return _DEFAULT_SKILLS_DIR


def _parse_skill_md(path: Path) -> SkillMeta | None:
    """Parse a single SKILL.md file into SkillMeta.

    Expected format:
    ---
    name: Brainstorming
    summary: Generate creative angles before planning
    allowed_stages:
      - planner
    version: "1.0"
    ---

    Skill body follows the frontmatter and is treated as the instruction payload.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None

    if not text.startswith("---"):
        return _build_meta_from_defaults(path, text)

    # Split frontmatter from body
    parts = text.split("---", 2)
    if len(parts) < 3:
        return _build_meta_from_defaults(path, text)

    frontmatter_text = parts[1].strip()
    body = parts[2].strip()

    try:
        frontmatter: dict[str, Any] = yaml.safe_load(frontmatter_text) or {}
    except yaml.YAMLError:
        return _build_meta_from_defaults(path, text)

    if not isinstance(frontmatter, dict):
        return _build_meta_from_defaults(path, text)

    skill_id = path.stem
    name = frontmatter.get("name") or skill_id
    summary = frontmatter.get("summary") or ""
    allowed_stages = frontmatter.get("allowed_stages", [])
    version = frontmatter.get("version")

    if not allowed_stages:
        allowed_stages = list(_SUPPORTED_STAGES)

    return SkillMeta(
        skill_id=skill_id,
        name=name,
        path=str(path),
        summary=summary,
        allowed_stages=allowed_stages,
        version=version,
    )


def _build_meta_from_defaults(path: Path, text: str) -> SkillMeta:
    skill_id = path.stem
    return SkillMeta(
        skill_id=skill_id,
        name=skill_id,
        path=str(path),
        summary=text[:200],
        allowed_stages=list(_SUPPORTED_STAGES),
        version=None,
    )


class SkillRegistry:
    """Registry of locally available skills.

    Responsibilities:
    - Scan a directory for SKILL.md files.
    - Parse frontmatter into SkillMeta objects.
    - Provide lookup by skill_id.

    Not responsible for:
    - Stage compatibility validation (SkillGuard).
    - Prompt composition (PromptComposer).
    """

    def __init__(self, skills_dir: Path | None = None) -> None:
        self._skills_dir = skills_dir or _resolve_skills_dir()
        self._skills: dict[str, SkillMeta] | None = None

    def scan(self) -> list[SkillMeta]:
        """Scan the skills directory and return all discovered skills."""
        if self._skills is not None:
            return list(self._skills.values())

        self._skills = {}
        if not self._skills_dir.exists() or not self._skills_dir.is_dir():
            return []

        for path in self._skills_dir.glob("*.md"):
            meta = _parse_skill_md(path)
            if meta is not None:
                self._skills[meta.skill_id] = meta

        return list(self._skills.values())

    def get_skill(self, skill_id: str) -> SkillMeta | None:
        """Look up a skill by its id. Returns None if not found."""
        if self._skills is None:
            self.scan()
        return self._skills.get(skill_id) if self._skills else None

    def list_skills(self) -> list[SkillMeta]:
        """Return all discovered skills."""
        return self.scan()

    def reload(self) -> None:
        """Invalidate the cache so the next scan re-reads from disk."""
        self._skills = None
