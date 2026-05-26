"""Acceptance test for M45-T004: provider missing blocks execution.

test_id: M45-T004
public_entrypoint: WorkflowService.step_workflow
"""

from pathlib import Path

from app.runtime.bootstrap import RuntimeBootstrap
from app.service.workflow_service import WorkflowService
from app.storage.workflow_store import WorkflowStore
from app.workflows.article.input import ArticleWorkflowInput
from app.workflows.article.models import ArticleStage, WorkflowStatus


def test_provider_missing_blocks_execution_without_stage_advance(
    tmp_path: Path,
    monkeypatch,
):
    """未配置 provider 时不允许 workflow 伪成功推进 stage。"""
    monkeypatch.delenv("AFPY_LLM_API_KEY", raising=False)
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=None)
    workflow_service = WorkflowService(
        WorkflowStore(tmp_path),
        bootstrap.article_store,
        bootstrap.checkpoint_service,
    )
    input_data = ArticleWorkflowInput(
        slug="missing-provider",
        raw_idea="写一篇关于 provider gate 的文章",
    )
    workflow_service.create_workflow(input_data)

    updated = workflow_service.step_workflow(
        "missing-provider",
        bootstrap.orchestrator.step,
        input_data.raw_idea,
        input_data,
    )

    assert updated.stage == ArticleStage.IDEA_RECEIVED
    assert updated.status == WorkflowStatus.FAILED
    assert updated.last_blocked_reason is not None
    assert "LLM provider not configured" in updated.last_blocked_reason
