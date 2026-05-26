# justification:
#   reason: "initial acceptance test skeleton for M45-T009"
#   design_id: "M45-T009"
#   is_design_change: false
"""Acceptance test for M45-T009: final artifact visible after completed workflow.

Verifies that after workflow status is COMPLETED, final.md is accessible
via the public read_artifact API.

test_id: M45-T009
public_entrypoint: WorkflowService.read_artifact
"""

import pytest
from pathlib import Path
import tempfile

from app.storage.workflow_store import WorkflowStore
from app.storage.article_store import ArticleStore
from app.service.workflow_service import WorkflowService
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.input import ArticleWorkflowInput
from app.workflows.article.models import ArticleWorkflowRun, WorkflowStatus, ArticleStage


@pytest.fixture
def workflow_service():
    with tempfile.TemporaryDirectory() as tmpdir:
        base = Path(tmpdir)
        store = WorkflowStore(base)
        article_store = ArticleStore(base)
        checkpoint_service = CheckpointService(base)
        yield WorkflowService(store, article_store, checkpoint_service)


def test_final_artifact_visible_after_completed_workflow(workflow_service):
    """COMPLETED workflow 的 final.md 必须可通过 read_artifact 读取。

    Observable behavior:
    - after workflow status is COMPLETED, final.md is accessible via read_artifact
    - UI shows final artifact content, not just "completed" status

    This test must NOT:
    - mark workflow as completed without producing final.md
    - bypass public_entrypoint to read artifact
    """
    input_data = ArticleWorkflowInput(slug="test-article", raw_idea="A valid idea")
    workflow_service.create_workflow(input_data)

    # Write final artifact directly
    article_store = workflow_service._article_store
    article_store.write_artifact(
        slug="test-article",
        artifact_type="final",
        content="# Final Article\n\nThis is the final content.",
    )

    # Mark workflow as completed via store directly
    workflow = workflow_service.get_workflow("test-article")
    updated_data = workflow.to_dict()
    updated_data["status"] = WorkflowStatus.COMPLETED.value
    updated_data["stage"] = ArticleStage.FINAL_READY.value
    workflow = ArticleWorkflowRun.from_dict(updated_data)
    workflow_service._store.save_workflow_run(workflow)

    # final.md must be accessible via public API
    content = workflow_service.read_artifact("test-article", "final")
    assert content == "# Final Article\n\nThis is the final content."
    assert "Final Article" in content
    assert len(content) > 20
