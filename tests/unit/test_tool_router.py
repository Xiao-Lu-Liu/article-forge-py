"""Unit tests for ToolRouter dispatch and allowed_tools enforcement."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.llm.base import ToolCall
from app.runtime.tool_router import ToolRouter
from app.runtime.workspace_manager import WorkspaceManager
from app.storage.workflow_store import WorkflowStore
from app.tools.base import ApprovalRequiredError, ToolExecutionError
from app.workflows.article.models import ArticleStage, ArticleWorkflowRun, WorkflowStatus


@pytest.fixture
def router(tmp_path: Path) -> ToolRouter:
    """A ToolRouter backed by a temp workspace."""
    wm = WorkspaceManager(base_dir=tmp_path)
    return ToolRouter(wm)


class TestToolRouterDispatch:
    """Pin: ToolRouter routes allowed tools and rejects disallowed ones."""

    def test_dispatches_fs_read(self, router: ToolRouter, tmp_path: Path) -> None:
        (tmp_path / "data.txt").write_text("hello", encoding="utf-8")
        call = ToolCall(call_id="c1", tool_name="fs_read", arguments={"path": "data.txt"})
        result = router.dispatch(call, allowed_tools=["fs_read"])
        assert result.content == "hello"

    def test_dispatches_human_input(self, router: ToolRouter) -> None:
        call = ToolCall(call_id="c2", tool_name="human_input", arguments={"prompt": "go"})
        result = router.dispatch(call, allowed_tools=["human_input"])
        assert "Waiting for human input" in result.content

    def test_rejects_disallowed_tool(self, router: ToolRouter) -> None:
        call = ToolCall(call_id="c3", tool_name="fs_write", arguments={"path": "x", "content": "y"})
        with pytest.raises(ToolExecutionError, match="not in the agent's allowed_tools"):
            router.dispatch(call, allowed_tools=["fs_read"])

    def test_rejects_unknown_tool(self, router: ToolRouter) -> None:
        call = ToolCall(call_id="c4", tool_name="unknown_tool", arguments={})
        with pytest.raises(ToolExecutionError, match="not registered"):
            router.dispatch(call, allowed_tools=["unknown_tool"])

    def test_fs_write_raises_approval_required(self, router: ToolRouter, tmp_path: Path) -> None:
        call = ToolCall(call_id="c5", tool_name="fs_write", arguments={"path": "out.txt", "content": "x"})
        with pytest.raises(ApprovalRequiredError):
            router.dispatch(call, allowed_tools=["fs_write"])
        # File must not be created.
        assert not (tmp_path / "out.txt").exists()

    def test_planner_cannot_write_draft_at_plan_ready(self, router: ToolRouter, tmp_path: Path) -> None:
        runtime_base = tmp_path.parent
        workflow = ArticleWorkflowRun(
            workflow_run_id="wf-1",
            slug="article-a",
            status=WorkflowStatus.RUNNING,
            stage=ArticleStage.PLAN_READY,
            round=1,
            input_ref="article-a",
        )
        WorkflowStore(runtime_base).save_workflow_run(workflow)

        call = ToolCall(
            call_id="c-policy",
            tool_name="fs_write",
            arguments={"path": "draft-v1.md", "content": "bad"},
        )
        with pytest.raises(ToolExecutionError, match="Artifact policy violation"):
            router.dispatch(
                call,
                allowed_tools=["fs_write"],
                agent_name="planner",
                workflow_run_id="wf-1",
            )


class TestToolRouterDispatchApproved:
    """Pin: dispatch_approved performs the real mutation for pre-approved calls."""

    def test_fs_write_approved_creates_file(self, router: ToolRouter, tmp_path: Path) -> None:
        call = ToolCall(call_id="c6", tool_name="fs_write", arguments={"path": "out.txt", "content": "written"})
        result = router.dispatch_approved(call, allowed_tools=["fs_write"])
        assert "written successfully" in result.content
        assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "written"

    def test_non_approved_tool_falls_back_to_dispatch(self, router: ToolRouter, tmp_path: Path) -> None:
        (tmp_path / "data.txt").write_text("fallback", encoding="utf-8")
        call = ToolCall(call_id="c7", tool_name="fs_read", arguments={"path": "data.txt"})
        result = router.dispatch_approved(call, allowed_tools=["fs_read"])
        assert result.content == "fallback"
