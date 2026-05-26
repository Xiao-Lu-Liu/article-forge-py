"""Unit tests for workflow next-action display logic."""

from __future__ import annotations

from pathlib import Path

from app.service.workflow_service import WorkflowService
from app.storage.article_store import ArticleStore
from app.storage.workflow_store import WorkflowStore
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.models import ArticleStage, ArticleWorkflowRun


def _service(tmp_path: Path) -> WorkflowService:
    return WorkflowService(
        WorkflowStore(tmp_path),
        ArticleStore(tmp_path),
        CheckpointService(tmp_path),
    )


def test_plan_ready_replan_without_current_plan_shows_planner(tmp_path: Path) -> None:
    service = _service(tmp_path)
    workflow = ArticleWorkflowRun(
        workflow_run_id="w1",
        slug="article-1",
        stage=ArticleStage.PLAN_READY,
        round=3,
    )
    service._store.save_workflow_run(workflow)
    service._article_store.write_artifact(
        "article-1",
        "fix_contract",
        '{"round": 3}',
        round=3,
    )

    action = service.get_next_action("article-1")

    assert action is not None
    assert action.agent == "planner"
    assert action.description == "Run planner"


def test_plan_ready_with_current_plan_without_validation_shows_contract_validator(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    workflow = ArticleWorkflowRun(
        workflow_run_id="w1",
        slug="article-1",
        stage=ArticleStage.PLAN_READY,
        round=3,
    )
    service._store.save_workflow_run(workflow)
    service._article_store.write_artifact("article-1", "plan", "# Plan v3", round=3)

    action = service.get_next_action("article-1")

    assert action is not None
    assert action.agent == "contract_validator"
    assert action.description == "Run contract validator"

