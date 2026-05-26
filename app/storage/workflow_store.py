"""Workflow store: durable persistence for ArticleWorkflowRun objects.

WorkflowStore persists the business-level workflow state so that workflows
can survive application restarts. It complements the runtime StateStore
which handles Session/Run persistence.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.workflows.article.models import (
    ArticleStage,
    ArticleWorkflowRun,
    WorkflowStatus,
)
from app.workflows.article.input import ArticleWorkflowInput


class WorkflowStore:
    """Persists ArticleWorkflowRun objects as JSON snapshots.

    Responsibilities:
    - Save and load ArticleWorkflowRun by id or slug.
    - List all workflow runs.
    - Enforce uniqueness of slug within the store.

    Not responsible for:
    - Runtime state/event persistence (Runtime stores).
    - Article artifact storage (ArticleStore).
    """

    def __init__(self, base_dir: Path) -> None:
        self._workflows_dir = base_dir / "workflows"
        self._workflows_dir.mkdir(parents=True, exist_ok=True)

    def _workflow_path(self, workflow_run_id: str) -> Path:
        return self._workflows_dir / f"{workflow_run_id}.json"

    def _slug_index_path(self) -> Path:
        return self._workflows_dir / "slug_index.json"

    @staticmethod
    def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
        """Write JSON atomically to avoid partially written files."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(f"{path.name}.tmp-{uuid4().hex}")
        with tmp_path.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
        tmp_path.replace(path)

    def _load_slug_index(self) -> dict[str, str]:
        """Map slug -> workflow_run_id."""
        path = self._slug_index_path()
        if not path.exists():
            return {}
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}

    def _save_slug_index(self, index: dict[str, str]) -> None:
        path = self._slug_index_path()
        self._write_json_atomic(path, index)

    def save_workflow_run(self, workflow_run: ArticleWorkflowRun) -> None:
        """Persist an ArticleWorkflowRun and update the slug index."""
        path = self._workflow_path(workflow_run.workflow_run_id)
        path.parent.mkdir(parents=True, exist_ok=True)

        self._write_json_atomic(path, workflow_run.to_dict())

        index = self._load_slug_index()
        index[workflow_run.slug] = workflow_run.workflow_run_id
        self._save_slug_index(index)

    def load_workflow_run(self, workflow_run_id: str) -> ArticleWorkflowRun | None:
        """Load a workflow run by its id."""
        path = self._workflow_path(workflow_run_id)
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return None
            return ArticleWorkflowRun.from_dict(data)
        except (json.JSONDecodeError, KeyError, OSError, TypeError, ValueError):
            return None

    def load_by_slug(self, slug: str) -> ArticleWorkflowRun | None:
        """Load a workflow run by its slug."""
        index = self._load_slug_index()
        workflow_run_id = index.get(slug)
        if workflow_run_id is None:
            return None
        return self.load_workflow_run(workflow_run_id)

    def list_workflow_runs(self) -> list[ArticleWorkflowRun]:
        """Load all workflow runs, sorted by creation time."""
        results: list[ArticleWorkflowRun] = []
        for path in self._workflows_dir.glob("*.json"):
            if path.name == "slug_index.json":
                continue
            try:
                with path.open("r", encoding="utf-8") as f:
                    data = json.load(f)
                results.append(ArticleWorkflowRun.from_dict(data))
            except (json.JSONDecodeError, KeyError):
                continue
        results.sort(key=lambda w: w.created_at)
        return results

    def delete_workflow_run(self, workflow_run_id: str) -> bool:
        """Delete a workflow run and its slug index entry. Returns True if deleted."""
        workflow_run = self.load_workflow_run(workflow_run_id)
        if workflow_run is None:
            return False

        path = self._workflow_path(workflow_run_id)
        path.unlink(missing_ok=True)

        index = self._load_slug_index()
        index.pop(workflow_run.slug, None)
        self._save_slug_index(index)
        return True

    def workflow_exists(self, slug: str) -> bool:
        """Return True if a workflow with this slug already exists."""
        return slug in self._load_slug_index()

    # ------------------------------------------------------------------
    # ArticleWorkflowInput persistence
    # ------------------------------------------------------------------

    def _input_path(self, slug: str) -> Path:
        """Return the path for the ArticleWorkflowInput JSON file."""
        return self._workflows_dir / f"{slug}.input.json"

    def save_workflow_input(self, input_data: ArticleWorkflowInput) -> None:
        """Persist an ArticleWorkflowInput by slug.

        Raises:
            ValueError: If an input for this slug already exists.
        """
        path = self._input_path(input_data.slug)
        if path.exists():
            raise ValueError(f"ArticleWorkflowInput already exists for slug: {input_data.slug}")

        self._write_json_atomic(path, input_data.to_dict())

    def load_workflow_input(self, slug: str) -> ArticleWorkflowInput | None:
        """Load an ArticleWorkflowInput by slug.

        Returns None if the input does not exist.
        """
        path = self._input_path(slug)
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return None
            return ArticleWorkflowInput.from_dict(data)
        except (json.JSONDecodeError, OSError, KeyError, TypeError, ValueError):
            return None

    def delete_workflow_input(self, slug: str) -> bool:
        """Delete an ArticleWorkflowInput by slug. Returns True if deleted."""
        path = self._input_path(slug)
        if not path.exists():
            return False
        path.unlink()
        return True
