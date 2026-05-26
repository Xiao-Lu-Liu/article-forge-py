"""Unit tests for workflow artifact write policy."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.storage.workflow_store import WorkflowStore
from app.tools.base import ToolExecutionError
from app.workflows.article.artifact_policy import validate_fs_write_path
from app.workflows.article.models import ArticleStage, ArticleWorkflowRun


def _save_workflow(base_dir: Path, workflow: ArticleWorkflowRun) -> None:
    WorkflowStore(base_dir).save_workflow_run(workflow)


def test_planner_replan_locks_existing_contract(tmp_path: Path) -> None:
    runtime_base = tmp_path / "runtime"
    contract_path = runtime_base / "workspace" / "articles" / "s1" / "contract-v1.json"
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    contract_path.write_text('{"round": 1}', encoding="utf-8")
    _save_workflow(
        runtime_base,
        ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=1,
        ),
    )

    validate_fs_write_path(
        runtime_base,
        workflow_run_id="w1",
        agent_name="planner",
        target_path="articles/s1/plan-v1.md",
    )
    with pytest.raises(ToolExecutionError, match="contract-v1.json"):
        validate_fs_write_path(
            runtime_base,
            workflow_run_id="w1",
            agent_name="planner",
            target_path="articles/s1/contract-v1.json",
        )


def test_agents_cannot_write_system_generated_series_context(tmp_path: Path) -> None:
    runtime_base = tmp_path / "runtime"
    _save_workflow(
        runtime_base,
        ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.INTENT_READY,
            round=1,
        ),
    )

    with pytest.raises(ToolExecutionError, match="series-context.md"):
        validate_fs_write_path(
            runtime_base,
            workflow_run_id="w1",
            agent_name="researcher",
            target_path="articles/s1/series-context.md",
        )


def test_planner_contract_revision_checkpoint_unlocks_contract(tmp_path: Path) -> None:
    runtime_base = tmp_path / "runtime"
    contract_path = runtime_base / "workspace" / "articles" / "s1" / "contract-v1.json"
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    contract_path.write_text('{"round": 1}', encoding="utf-8")
    _save_workflow(
        runtime_base,
        ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=1,
            contract_revision_allowed=True,
        ),
    )

    validate_fs_write_path(
        runtime_base,
        workflow_run_id="w1",
        agent_name="planner",
        target_path="articles/s1/contract-v1.json",
    )


def test_round2_planner_replan_updates_plan_only_and_locks_contracts(tmp_path: Path) -> None:
    runtime_base = tmp_path / "runtime"
    _save_workflow(
        runtime_base,
        ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=2,
        ),
    )

    validate_fs_write_path(
        runtime_base,
        workflow_run_id="w1",
        agent_name="planner",
        target_path="articles/s1/plan-v2.md",
    )
    with pytest.raises(ToolExecutionError, match="fix-contract-v2.json"):
        validate_fs_write_path(
            runtime_base,
            workflow_run_id="w1",
            agent_name="planner",
            target_path="articles/s1/fix-contract-v2.json",
        )
    with pytest.raises(ToolExecutionError, match="contract-v2.json"):
        validate_fs_write_path(
            runtime_base,
            workflow_run_id="w1",
            agent_name="planner",
            target_path="articles/s1/contract-v2.json",
        )
