"""Unit tests for SkillGuard."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.workflows.article.skills.guard import SkillGuard
from app.workflows.article.skills.registry import SkillRegistry


class TestSkillGuard:
    def test_resolve_valid_skill_and_stage(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "brainstorming.md").write_text(
            "---\nname: Brainstorming\nallowed_stages:\n  - planner\n---\n\nBe creative.\n",
            encoding="utf-8",
        )
        registry = SkillRegistry(skills_dir=skills_dir)
        guard = SkillGuard(registry)
        result = guard.resolve("planner", "brainstorming")
        assert result.resolved is True
        assert result.skill_id == "brainstorming"
        assert result.skill_prompt == "Be creative."
        assert result.fallback_reason is None

    def test_resolve_missing_skill(self, tmp_path: Path) -> None:
        registry = SkillRegistry(skills_dir=tmp_path / "skills")
        guard = SkillGuard(registry)
        result = guard.resolve("planner", "missing")
        assert result.resolved is False
        assert result.fallback_reason is not None
        assert "not found" in result.fallback_reason

    def test_resolve_stage_not_allowed(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "writer-only.md").write_text(
            "---\nname: Writer Only\nallowed_stages:\n  - writer\n---\n\nWrite well.\n",
            encoding="utf-8",
        )
        registry = SkillRegistry(skills_dir=skills_dir)
        guard = SkillGuard(registry)
        result = guard.resolve("planner", "writer-only")
        assert result.resolved is False
        assert "does not allow stage" in result.fallback_reason

    def test_resolve_missing_skill_file_after_scan(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        path = skills_dir / "vanishing.md"
        path.write_text("---\nname: Vanishing\n---\n\nBody", encoding="utf-8")
        registry = SkillRegistry(skills_dir=skills_dir)
        registry.scan()  # populate cache before file disappears
        guard = SkillGuard(registry)
        path.unlink()
        result = guard.resolve("planner", "vanishing")
        assert result.resolved is False
        assert "Failed to read" in result.fallback_reason

    def test_resolve_empty_skill_id_returns_not_resolved(self, tmp_path: Path) -> None:
        registry = SkillRegistry(skills_dir=tmp_path / "skills")
        guard = SkillGuard(registry)
        result = guard.resolve("planner", "")
        assert result.resolved is False
        assert "No skill_id" in result.fallback_reason
