"""Persistence layer for WorkflowSkillConfig.

Mirrors the pattern used by WorkflowStore: atomic JSON write, graceful read.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.workflows.article.skills.models import WorkflowSkillConfig


class SkillConfigStore:
    """Store for per-workflow stage-to-skill bindings.

    Responsibilities:
    - Persist and load WorkflowSkillConfig as JSON.
    - Gracefully degrade to empty config on read failure.

    Not responsible for:
    - Validation of skill_ids or stages.
    """

    def __init__(self, base_dir: Path) -> None:
        self._configs_dir = base_dir / "workflows" / "skill_configs"

    def _config_path(self, workflow_run_id: str) -> Path:
        return self._configs_dir / f"{workflow_run_id}.json"

    def load(self, workflow_run_id: str) -> WorkflowSkillConfig:
        """Load config for a workflow. Returns empty config on any read failure."""
        path = self._config_path(workflow_run_id)
        if not path.exists():
            return WorkflowSkillConfig(workflow_run_id=workflow_run_id)

        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError, TypeError):
            return WorkflowSkillConfig(workflow_run_id=workflow_run_id)

        if not isinstance(data, dict):
            return WorkflowSkillConfig(workflow_run_id=workflow_run_id)

        try:
            return WorkflowSkillConfig.from_dict(data)
        except (KeyError, ValueError, TypeError):
            return WorkflowSkillConfig(workflow_run_id=workflow_run_id)

    def save(self, config: WorkflowSkillConfig) -> None:
        """Persist config atomically."""
        path = self._config_path(config.workflow_run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            json.dump(config.to_dict(), f, indent=2, ensure_ascii=False)
        tmp_path.replace(path)
