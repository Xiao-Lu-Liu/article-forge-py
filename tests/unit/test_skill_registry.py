"""Unit tests for SkillRegistry."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.workflows.article.skills.registry import SkillRegistry, _parse_skill_md


class TestSkillRegistryScan:
    def test_scan_finds_skills_in_directory(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "brainstorming.md").write_text(
            "---\nname: Brainstorming\nsummary: Generate angles\nallowed_stages:\n  - planner\n---\n\nBe creative.\n",
            encoding="utf-8",
        )
        registry = SkillRegistry(skills_dir=skills_dir)
        skills = registry.scan()
        assert len(skills) == 1
        assert skills[0].skill_id == "brainstorming"
        assert skills[0].name == "Brainstorming"

    def test_scan_returns_empty_list_when_directory_missing(self, tmp_path: Path) -> None:
        registry = SkillRegistry(skills_dir=tmp_path / "nonexistent")
        assert registry.scan() == []

    def test_scan_returns_empty_list_when_no_skill_files(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "readme.txt").write_text("not a skill", encoding="utf-8")
        registry = SkillRegistry(skills_dir=skills_dir)
        assert registry.scan() == []

    def test_scan_ignores_non_md_files(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "brainstorming.md").write_text("---\nname: B\n---\n\nBody", encoding="utf-8")
        (skills_dir / "readme.txt").write_text("not a skill", encoding="utf-8")
        registry = SkillRegistry(skills_dir=skills_dir)
        skills = registry.scan()
        assert len(skills) == 1
        assert skills[0].skill_id == "brainstorming"


class TestParseSkillMd:
    def test_parse_valid_skill_md(self, tmp_path: Path) -> None:
        path = tmp_path / "test-skill.md"
        path.write_text(
            "---\nname: Test Skill\nsummary: A test skill\nallowed_stages:\n  - writer\nversion: '1.0'\n---\n\nInstruction body.\n",
            encoding="utf-8",
        )
        meta = _parse_skill_md(path)
        assert meta is not None
        assert meta.skill_id == "test-skill"
        assert meta.name == "Test Skill"
        assert meta.summary == "A test skill"
        assert meta.allowed_stages == ["writer"]
        assert meta.version == "1.0"

    def test_parse_skill_md_missing_frontmatter(self, tmp_path: Path) -> None:
        path = tmp_path / "plain.md"
        path.write_text("Just markdown content.", encoding="utf-8")
        meta = _parse_skill_md(path)
        assert meta is not None
        assert meta.name == "plain"
        assert meta.allowed_stages == ["intent_clarifier", "planner", "writer", "reviewer", "fact_checker"]

    def test_parse_skill_md_invalid_yaml_returns_none(self, tmp_path: Path) -> None:
        path = tmp_path / "bad.md"
        path.write_text("---\n{ invalid yaml\n---\n\nBody", encoding="utf-8")
        meta = _parse_skill_md(path)
        assert meta is not None
        assert meta.name == "bad"

    def test_parse_skill_md_missing_name_uses_filename(self, tmp_path: Path) -> None:
        path = tmp_path / "fallback-name.md"
        path.write_text("---\nsummary: No name here\n---\n\nBody", encoding="utf-8")
        meta = _parse_skill_md(path)
        assert meta is not None
        assert meta.name == "fallback-name"

    def test_parse_skill_md_default_allowed_stages(self, tmp_path: Path) -> None:
        path = tmp_path / "all-stages.md"
        path.write_text("---\nname: All\n---\n\nBody", encoding="utf-8")
        meta = _parse_skill_md(path)
        assert meta is not None
        assert meta.allowed_stages == ["intent_clarifier", "planner", "writer", "reviewer", "fact_checker"]


class TestSkillRegistryLookup:
    def test_get_skill_by_id(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "find-me.md").write_text("---\nname: Find Me\n---\n\nBody", encoding="utf-8")
        registry = SkillRegistry(skills_dir=skills_dir)
        meta = registry.get_skill("find-me")
        assert meta is not None
        assert meta.skill_id == "find-me"

    def test_get_skill_missing_returns_none(self, tmp_path: Path) -> None:
        registry = SkillRegistry(skills_dir=tmp_path / "skills")
        assert registry.get_skill("missing") is None

    def test_list_skills_returns_all_scanned(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "a.md").write_text("---\nname: A\n---\n\nBody", encoding="utf-8")
        (skills_dir / "b.md").write_text("---\nname: B\n---\n\nBody", encoding="utf-8")
        registry = SkillRegistry(skills_dir=skills_dir)
        skills = registry.list_skills()
        assert len(skills) == 2
        ids = {s.skill_id for s in skills}
        assert ids == {"a", "b"}
