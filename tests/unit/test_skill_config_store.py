"""Unit tests for SkillConfigStore."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.workflows.article.skills.config_store import SkillConfigStore
from app.workflows.article.skills.models import WorkflowSkillConfig


class TestSkillConfigStore:
    def test_load_missing_returns_empty_config(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        config = store.load("wf-123")
        assert config.workflow_run_id == "wf-123"
        assert config.stage_skill_map == {}

    def test_save_and_load_roundtrip(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        config = WorkflowSkillConfig(
            workflow_run_id="wf-456",
            stage_skill_map={"plan_ready": "brainstorming"},
        )
        store.save(config)
        loaded = store.load("wf-456")
        assert loaded.workflow_run_id == "wf-456"
        assert loaded.stage_skill_map == {"plan_ready": "brainstorming"}

    def test_load_corrupted_json_returns_empty(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        path = tmp_path / "workflows" / "skill_configs" / "wf-bad.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not json", encoding="utf-8")
        config = store.load("wf-bad")
        assert config.workflow_run_id == "wf-bad"
        assert config.stage_skill_map == {}

    def test_load_empty_file_returns_empty(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        path = tmp_path / "workflows" / "skill_configs" / "wf-empty.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        config = store.load("wf-empty")
        assert config.workflow_run_id == "wf-empty"
        assert config.stage_skill_map == {}

    def test_save_creates_parent_directories(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        config = WorkflowSkillConfig(workflow_run_id="wf-new")
        store.save(config)
        assert (tmp_path / "workflows" / "skill_configs" / "wf-new.json").exists()

    def test_save_overwrites_existing(self, tmp_path: Path) -> None:
        store = SkillConfigStore(tmp_path)
        config1 = WorkflowSkillConfig(
            workflow_run_id="wf-overwrite",
            stage_skill_map={"plan_ready": "a"},
        )
        store.save(config1)
        config2 = WorkflowSkillConfig(
            workflow_run_id="wf-overwrite",
            stage_skill_map={"plan_ready": "b", "writer": "c"},
        )
        store.save(config2)
        loaded = store.load("wf-overwrite")
        assert loaded.stage_skill_map == {"plan_ready": "b", "writer": "c"}
