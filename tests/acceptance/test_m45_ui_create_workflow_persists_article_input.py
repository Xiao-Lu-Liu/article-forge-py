# justification:
#   reason: "initial acceptance test skeleton for M45-T002"
#   design_id: "M45-T002"
#   is_design_change: false
"""Acceptance test for M45-T002: UI create workflow persists article input.

Verifies that when a workflow is created via WorkflowService, the full
article input (not just slug) is persisted and retrievable.

test_id: M45-T002
public_entrypoint: WorkflowService.create_workflow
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


def test_ui_create_workflow_persists_article_input(workflow_service):
    """UI 表单数据必须全部持久化并可读取。

    Observable behavior:
    - after UI form submission, ArticleWorkflowInput is retrievable via get_workflow_input
    - all fields (raw_idea, target_reader, article_type, source_materials, constraints) are preserved

    This test must NOT:
    - save only slug without article input fields
    - bypass public_entrypoint
    - call private methods
    """
    input_data = ArticleWorkflowInput(
        slug="my-test-article",
        raw_idea="Write about Claude Code workflows",
        target_reader="高级开发者",
        article_type="实战",
        series_name="Claude Code 系列",
        series_position="第 3 篇",
        previous_article_slug="claude-code-agents",
        source_materials="https://docs.anthropic.com/claude-code",
        constraints="控制在 3000 字以内",
    )
    workflow_service.create_workflow(input_data)

    # All fields must be retrievable
    retrieved = workflow_service.get_workflow_input("my-test-article")
    assert retrieved is not None
    assert retrieved.slug == "my-test-article"
    assert retrieved.raw_idea == "Write about Claude Code workflows"
    assert retrieved.target_reader == "高级开发者"
    assert retrieved.article_type == "实战"
    assert retrieved.series_name == "Claude Code 系列"
    assert retrieved.series_position == "第 3 篇"
    assert retrieved.previous_article_slug == "claude-code-agents"
    assert retrieved.source_materials == "https://docs.anthropic.com/claude-code"
    assert retrieved.constraints == "控制在 3000 字以内"

    # Workflow must have input_ref set
    workflow = workflow_service.get_workflow("my-test-article")
    assert workflow.input_ref == "my-test-article"
