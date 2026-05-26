"""Integration tests for skill stage binding."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.workflows.article.skills.config_store import SkillConfigStore
from app.workflows.article.skills.registry import SkillRegistry
from app.workflows.article.skills.service import SkillService


class TestSkillBinding:
    def test_binding_planner_skill_injects_skill_text(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "brainstorming.md").write_text(
            "---\nname: Brainstorming\nallowed_stages:\n  - plan_ready\n---\n\nGenerate creative angles.\n",
            encoding="utf-8",
        )
        store = SkillConfigStore(tmp_path)
        service = SkillService(
            registry=SkillRegistry(skills_dir=skills_dir),
            config_store=store,
        )
        service.bind_skill("wf-test", "plan_ready", "brainstorming")
        base = "You are a Planner."
        prompt, result = service.get_prompt_for_stage("wf-test", "plan_ready", base)
        assert result.resolved is True
        assert "Generate creative angles." in prompt
        assert "Skill Instructions" in prompt

    def test_missing_skill_falls_back_and_workflow_runnable(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        service = SkillService(registry=SkillRegistry(), config_store=store)
        service.bind_skill("wf-missing", "plan_ready", "nonexistent")
        base = "You are a Planner."
        prompt, result = service.get_prompt_for_stage("wf-missing", "plan_ready", base)
        assert prompt == base
        assert result.resolved is False
        assert result.fallback_reason is not None

    def test_skill_resolution_event_emitted_on_fallback(self, tmp_path: Path) -> None:
        from app.runtime.event_store import EventStore
        events_dir = tmp_path / "events"
        events_dir.mkdir()
        event_store = EventStore(events_dir)
        store = SkillConfigStore(tmp_path)
        service = SkillService(
            registry=SkillRegistry(),
            config_store=store,
            event_store=event_store,
        )
        service.bind_skill("wf-event", "plan_ready", "missing")
        service.get_prompt_for_stage("wf-event", "plan_ready", "Base.")
        events = event_store.read_all("global")
        types = [e.event_type for e in events]
        assert "workflow.skill.resolve_failed" in types
        assert "workflow.skill.fallback" in types
