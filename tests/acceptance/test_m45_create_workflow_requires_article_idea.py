# justification:
#   reason: "initial acceptance test skeleton for M45-T001"
#   design_id: "M45-T001"
#   is_design_change: false
"""Acceptance test for M45-T001: create workflow requires article idea.

Verifies that WorkflowService.create_workflow raises ValueError for empty
raw_idea and persists ArticleWorkflowInput to disk.

test_id: M45-T001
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


def test_create_workflow_requires_article_idea(workflow_service):
    """Empty raw_idea 必须抛出 ValueError。

    Observable behavior:
    - create_workflow raises ValueError when raw_idea is ""
    - create_workflow raises ValueError when raw_idea is only whitespace

    This test must NOT:
    - manually mutate workflow state
    - call private methods
    - bypass public_entrypoint
    """
    input_data = ArticleWorkflowInput(slug="test-article", raw_idea="")
    with pytest.raises(ValueError, match="raw_idea"):
        workflow_service.create_workflow(input_data)

    input_data_whitespace = ArticleWorkflowInput(slug="test-article-2", raw_idea="   ")
    with pytest.raises(ValueError, match="raw_idea"):
        workflow_service.create_workflow(input_data_whitespace)


def test_ui_create_workflow_persists_article_input(workflow_service):
    """ArticleWorkflowInput 必须在创建后可通过 get_workflow_input 读取。

    Observable behavior:
    - after create_workflow, get_workflow_input returns the saved input
    - all fields are preserved (raw_idea, target_reader, article_type, etc.)
    - workflow_run.input_ref points to the input slug

    This test must NOT:
    - manually write input JSON files
    - bypass public_entrypoint
    - call private methods
    """
    input_data = ArticleWorkflowInput(
        slug="test-article",
        raw_idea="How to build Claude Code agents",
        target_reader="中级开发者",
        article_type="入门",
        series_name="Claude Code 系列",
        series_position="第 2 篇",
        previous_article_slug="claude-code-intro",
        source_materials="https://docs.anthropic.com",
        constraints="不要写得太长",
    )
    workflow_run = workflow_service.create_workflow(input_data)

    # Verify input is retrievable
    retrieved = workflow_service.get_workflow_input("test-article")
    assert retrieved is not None
    assert retrieved.slug == "test-article"
    assert retrieved.raw_idea == "How to build Claude Code agents"
    assert retrieved.target_reader == "中级开发者"
    assert retrieved.article_type == "入门"
    assert retrieved.series_name == "Claude Code 系列"
    assert retrieved.series_position == "第 2 篇"
    assert retrieved.previous_article_slug == "claude-code-intro"
    assert retrieved.source_materials == "https://docs.anthropic.com"
    assert retrieved.constraints == "不要写得太长"

    # Verify workflow_run has input_ref
    assert workflow_run.input_ref == "test-article"
