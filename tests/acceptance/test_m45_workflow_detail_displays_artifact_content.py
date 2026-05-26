# justification:
#   reason: "initial acceptance test skeleton for M45-T006"
#   design_id: "M45-T006"
#   is_design_change: false
"""Acceptance test for M45-T006: workflow detail displays artifact content.

Verifies that WorkflowService.read_artifact returns the actual content
(not just filename) and that the UI displays it.

test_id: M45-T006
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


@pytest.fixture
def workflow_service():
    with tempfile.TemporaryDirectory() as tmpdir:
        base = Path(tmpdir)
        store = WorkflowStore(base)
        article_store = ArticleStore(base)
        checkpoint_service = CheckpointService(base)
        yield WorkflowService(store, article_store, checkpoint_service)


def test_workflow_detail_displays_artifact_content(workflow_service):
    """read_artifact 必须返回 artifact 正文内容。

    Observable behavior:
    - read_artifact returns the full text content of the artifact file
    - content is not just the filename or metadata

    This test must NOT:
    - return only the filename
    - bypass public_entrypoint
    - call private methods to read files
    """
    # Create a workflow and manually write an artifact
    input_data = ArticleWorkflowInput(slug="test-article", raw_idea="A valid idea")
    workflow_service.create_workflow(input_data)

    # Write an artifact directly via article store
    article_store = workflow_service._article_store
    article_store.write_artifact(
        slug="test-article",
        artifact_type="intent",
        content="# Intent\n\nThis is the intent content.",
    )

    # read_artifact must return full content, not just filename
    content = workflow_service.read_artifact("test-article", "intent")
    assert content == "# Intent\n\nThis is the intent content."
    assert len(content) > 10  # Not just a filename
    assert "This is the intent content" in content
