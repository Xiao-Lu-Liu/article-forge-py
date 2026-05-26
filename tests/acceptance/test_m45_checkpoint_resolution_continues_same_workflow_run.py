# justification:
#   reason: "initial acceptance test skeleton for M45-T007"
#   design_id: "M45-T007"
#   is_design_change: false
"""Acceptance test for M45-T007: checkpoint resolution continues same workflow run.

Verifies that checkpoint resolution preserves the same workflow_run_id
and transitions the workflow back to RUNNING.

test_id: M45-T007
public_entrypoint: WorkflowService.resolve_checkpoint
"""

import pytest
from pathlib import Path
import tempfile

from app.storage.workflow_store import WorkflowStore
from app.storage.article_store import ArticleStore
from app.service.workflow_service import WorkflowService
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.input import ArticleWorkflowInput
from app.workflows.article.models import WorkflowStatus


@pytest.fixture
def workflow_service():
    with tempfile.TemporaryDirectory() as tmpdir:
        base = Path(tmpdir)
        store = WorkflowStore(base)
        article_store = ArticleStore(base)
        checkpoint_service = CheckpointService(base)
        yield WorkflowService(store, article_store, checkpoint_service)


def test_checkpoint_resolution_continues_same_workflow_run(workflow_service):
    """resolve_checkpoint 后 workflow_run_id 必须保持不变。

    Observable behavior:
    - after resolve_checkpoint("continue"), same workflow_run_id is preserved
    - workflow status transitions to RUNNING
    - review-fail checkpoint resolution increments round

    This test must NOT:
    - create a new workflow run on checkpoint resolution
    - bypass public_entrypoint
    - manually mutate workflow status or round
    """
    input_data = ArticleWorkflowInput(slug="test-article", raw_idea="A valid idea")
    workflow_run = workflow_service.create_workflow(input_data)

    # Simulate a review-fail checkpoint
    checkpoint_service = workflow_service._checkpoint_service
    checkpoint = checkpoint_service.create_checkpoint(
        workflow_run_id=workflow_run.workflow_run_id,
        stage=workflow_run.stage,
        round=workflow_run.round,
        reason="review_failed",
        prompt="Review failed. Continue to next round?",
    )

    # Set workflow to waiting checkpoint
    workflow_run.status = WorkflowStatus.WAITING_CHECKPOINT
    workflow_run.active_checkpoint_id = checkpoint.checkpoint_id
    workflow_service._store.save_workflow_run(workflow_run)

    original_run_id = workflow_run.workflow_run_id
    original_round = workflow_run.round

    # Resolve checkpoint
    updated = workflow_service.resolve_checkpoint(
        "test-article",
        "continue",
        "Please focus the next plan on implementation details.",
    )

    # Same workflow_run_id
    assert updated.workflow_run_id == original_run_id

    # Status is RUNNING
    assert updated.status == WorkflowStatus.RUNNING

    # Round incremented for review-fail
    assert updated.round == original_round + 1
    assert updated.stage.value == "plan_ready"
    assert updated.human_feedback == "Please focus the next plan on implementation details."
