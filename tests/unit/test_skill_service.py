"""Unit tests for SkillService."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.runtime.event_store import EventStore
from app.workflows.article.skills.config_store import SkillConfigStore
from app.workflows.article.skills.registry import SkillRegistry
from app.workflows.article.skills.service import SkillService


class TestSkillServiceGetPrompt:
    def test_get_prompt_no_config_returns_base_unchanged(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        service = SkillService(registry=SkillRegistry(), config_store=store)
        base = "Base prompt."
        prompt, result = service.get_prompt_for_stage("wf-1", "plan_ready", base)
        assert prompt == base
        assert result.resolved is True

    def test_get_prompt_with_bound_skill_injects_text(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "brainstorming.md").write_text(
            "---\nname: Brainstorming\nallowed_stages:\n  - plan_ready\n---\n\nBe creative.\n",
            encoding="utf-8",
        )
        store = SkillConfigStore(tmp_path)
        service = SkillService(
            registry=SkillRegistry(skills_dir=skills_dir),
            config_store=store,
        )
        service.bind_skill("wf-2", "plan_ready", "brainstorming")
        base = "Base."
        prompt, result = service.get_prompt_for_stage("wf-2", "plan_ready", base)
        assert "Be creative." in prompt
        assert result.resolved is True
        assert result.skill_id == "brainstorming"

    def test_get_prompt_emits_applied_event(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "brainstorming.md").write_text(
            "---\nname: Brainstorming\nallowed_stages:\n  - plan_ready\n---\n\nBe creative.\n",
            encoding="utf-8",
        )
        events_dir = tmp_path / "events"
        events_dir.mkdir()
        event_store = EventStore(events_dir)
        store = SkillConfigStore(tmp_path)
        service = SkillService(
            registry=SkillRegistry(skills_dir=skills_dir),
            config_store=store,
            event_store=event_store,
        )
        service.bind_skill("wf-3", "plan_ready", "brainstorming")
        service.get_prompt_for_stage("wf-3", "plan_ready", "Base.")
        events = event_store.read_all("global")
        types = [e.event_type for e in events]
        assert "workflow.skill.applied" in types

    def test_get_prompt_emits_fallback_event_on_missing_skill(self, tmp_path: Path) -> None:
        events_dir = tmp_path / "events"
        events_dir.mkdir()
        event_store = EventStore(events_dir)
        store = SkillConfigStore(tmp_path)
        service = SkillService(
            registry=SkillRegistry(),
            config_store=store,
            event_store=event_store,
        )
        service.bind_skill("wf-4", "plan_ready", "missing")
        service.get_prompt_for_stage("wf-4", "plan_ready", "Base.")
        events = event_store.read_all("global")
        types = [e.event_type for e in events]
        assert "workflow.skill.resolve_failed" in types
        assert "workflow.skill.fallback" in types

    def test_get_prompt_fallback_on_stage_incompatible(self, tmp_path: Path) -> None:
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "writer-only.md").write_text(
            "---\nname: Writer Only\nallowed_stages:\n  - draft_ready\n---\n\nWrite.\n",
            encoding="utf-8",
        )
        store = SkillConfigStore(tmp_path)
        service = SkillService(
            registry=SkillRegistry(skills_dir=skills_dir),
            config_store=store,
        )
        service.bind_skill("wf-5", "plan_ready", "writer-only")
        prompt, result = service.get_prompt_for_stage("wf-5", "plan_ready", "Base.")
        assert prompt == "Base."
        assert result.resolved is False

    def test_get_prompt_no_event_store_does_not_crash(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        service = SkillService(registry=SkillRegistry(), config_store=store)
        prompt, result = service.get_prompt_for_stage("wf-6", "plan_ready", "Base.")
        assert prompt == "Base."


class TestSkillServiceBind:
    def test_bind_skill_emits_bound_event(self, tmp_path: Path) -> None:
        events_dir = tmp_path / "events"
        events_dir.mkdir()
        event_store = EventStore(events_dir)
        store = SkillConfigStore(tmp_path)
        service = SkillService(
            registry=SkillRegistry(),
            config_store=store,
            event_store=event_store,
        )
        service.bind_skill("wf-7", "plan_ready", "brainstorming")
        events = event_store.read_all("global")
        types = [e.event_type for e in events]
        assert "workflow.skill.bound" in types

    def test_bind_skill_unbind_removes_mapping(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        service = SkillService(registry=SkillRegistry(), config_store=store)
        service.bind_skill("wf-8", "plan_ready", "brainstorming")
        service.bind_skill("wf-8", "plan_ready", None)
        config = store.load("wf-8")
        assert "plan_ready" not in config.stage_skill_map

    def test_bind_skill_persists_config(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        service = SkillService(registry=SkillRegistry(), config_store=store)
        service.bind_skill("wf-9", "plan_ready", "brainstorming")
        config = store.load("wf-9")
        assert config.stage_skill_map == {"plan_ready": "brainstorming"}
