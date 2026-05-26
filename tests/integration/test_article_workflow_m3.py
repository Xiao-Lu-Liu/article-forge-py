"""M3 integration tests that pin article workflow behavior."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from app.llm.base import LLMProvider, Message, ModelTurnResult, ToolCall
from app.runtime.approval_service import ApprovalService
from app.runtime.approval_store import ApprovalStore
from app.runtime.event_store import EventStore
from app.runtime.models import AgentSpec, RunStatus
from app.runtime.run_engine import RunEngine
from app.runtime.run_lifecycle import RunLifecycle
from app.runtime.session_manager import SessionManager
from app.runtime.state_store import StateStore
from app.runtime.tool_router import ToolRouter
from app.runtime.workspace_manager import WorkspaceManager
from app.storage.article_store import ArticleStore
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.models import (
    ArticleStage,
    ArticleWorkflowRun,
    RunHistoryEntry,
    WorkflowStatus,
)
from app.workflows.article.orchestrator import ArticleOrchestrator


@pytest.fixture
def tmp_runtime_dir(tmp_path: Path) -> Path:
    return tmp_path / "runtime"


@pytest.fixture
def stack(tmp_runtime_dir: Path):
    """Factory fixture. Call stack(provider=FakeProvider(...)) to get wired orchestrator."""
    state_store = StateStore(tmp_runtime_dir)
    event_store = EventStore(tmp_runtime_dir / "events")
    session_manager = SessionManager(state_store)
    lifecycle = RunLifecycle(state_store, event_store)
    workspace = WorkspaceManager(base_dir=tmp_runtime_dir / "workspace")
    tool_router = ToolRouter(workspace)
    approval_store = ApprovalStore(tmp_runtime_dir)
    approval_service = ApprovalService(
        approval_store=approval_store,
        lifecycle=lifecycle,
        event_store=event_store,
        state_store=state_store,
        on_approved_callback=None,
    )
    article_store = ArticleStore(base_dir=tmp_runtime_dir)
    checkpoint_service = CheckpointService(base_dir=tmp_runtime_dir)

    def _build(provider: LLMProvider | None = None):
        engine = RunEngine(
            lifecycle=lifecycle,
            session_manager=session_manager,
            llm_provider=provider,
            tool_router=tool_router,
            approval_service=approval_service,
        )
        approval_service._on_approved = lambda run, session, approval: engine.resume_run(
            run, session, AgentSpec(name=run.agent_name, prompt_template="test", allowed_tools=[])
        )
        orchestrator = ArticleOrchestrator(
            run_engine=engine,
            session_manager=session_manager,
            article_store=article_store,
            checkpoint_service=checkpoint_service,
        )
        return orchestrator, engine, approval_service, article_store, checkpoint_service, session_manager

    return _build


class FakeProvider(LLMProvider):
    """Deterministic fake LLM for integration tests."""

    def __init__(
        self,
        response: str | None = None,
        tool_calls: list[ToolCall] | None = None,
        stop_reason: str = "completed",
    ) -> None:
        self.response = response
        self.tool_calls = tool_calls or []
        self.stop_reason = stop_reason

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str,
    ) -> ModelTurnResult:
        return ModelTurnResult(
            assistant_message=self.response,
            tool_calls=self.tool_calls,
            stop_reason=self.stop_reason,  # type: ignore[arg-type]
        )


def test_workflow_checkpoint_is_distinct_from_runtime_checkpoint(stack) -> None:
    """Pin: workflow checkpoint and runtime checkpoint are different states/objects."""
    # Part A: Runtime checkpoint triggered by fs_write approval.
    tool_call = ToolCall(
        call_id="c1",
        tool_name="fs_write",
        arguments={"path": "test.txt", "content": "hello"},
    )
    provider = FakeProvider(tool_calls=[tool_call], stop_reason="tool_call")
    orchestrator, engine, approval_service, article_store, checkpoint_service, session_manager = stack(provider)

    wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.IDEA_RECEIVED)
    wf = orchestrator.step(wf, user_input="write it")

    # Runtime checkpoint: WAITING_APPROVAL + ApprovalRequest.
    pending_approvals = approval_service.list_pending()
    assert len(pending_approvals) == 1
    assert pending_approvals[0].scope == "fs_write"

    # Part B: Workflow checkpoint triggered by review fail.
    article_store.write_artifact("s1", "review", "VERDICT: FAIL\n", round=1)
    wf2 = ArticleWorkflowRun(workflow_run_id="w2", slug="s1", stage=ArticleStage.REVIEW_READY, round=1)
    wf2 = orchestrator.step(wf2)

    # Workflow checkpoint: WAITING_CHECKPOINT + WorkflowCheckpoint.
    assert wf2.status == WorkflowStatus.WAITING_CHECKPOINT
    assert wf2.active_checkpoint_id is not None
    checkpoint = checkpoint_service.load_checkpoint(wf2.active_checkpoint_id)
    assert checkpoint is not None
    assert checkpoint.workflow_run_id == "w2"

    # Distinct: no ApprovalRequest was generated from the workflow checkpoint path.
    # (list_pending still only has the one from Part A, which has a different run_id.)
    assert not any(a.run_id == wf2.latest_run_id for a in approval_service.list_pending())


def test_review_fail_returns_to_next_round_plan(stack) -> None:
    """Pin: review fail returns to PLAN_READY with incremented round."""
    orchestrator, engine, approval_service, article_store, checkpoint_service, session_manager = stack()

    article_store.write_artifact("s1", "review", "VERDICT: FAIL\nNeeds work.", round=1)
    wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.REVIEW_READY, round=1)

    decision = orchestrator.decide_next_action(wf)
    assert decision.action == "checkpoint"
    assert decision.next_stage == ArticleStage.PLAN_READY

    # Simulate checkpoint creation and resolution.
    wf = orchestrator.step(wf)
    assert wf.status == WorkflowStatus.WAITING_CHECKPOINT
    cp_id = wf.active_checkpoint_id
    checkpoint_service.resolve_checkpoint(cp_id, "continue")

    # After resolution, orchestrator should auto-advance stage and round.
    wf = orchestrator.step(wf)
    assert wf.status == WorkflowStatus.RUNNING
    assert wf.active_checkpoint_id is None
    assert wf.stage == ArticleStage.PLAN_READY
    assert wf.round == 2

    # Next decision at PLAN_READY round 2 without contract -> planner.
    decision2 = orchestrator.decide_next_action(wf)
    assert decision2.action == "agent"
    assert decision2.next_agent == "planner"


def test_fact_check_blockers_prevent_final_ready(stack) -> None:
    """Pin: fact check blockers prevent transition to FINAL_READY."""
    orchestrator, engine, approval_service, article_store, checkpoint_service, session_manager = stack()

    # High risk should route to planner replan, not advance to final.
    article_store.write_artifact("s1", "fact_check", "总体风险：high\n", round=1)
    wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.FACT_CHECK_READY, round=1)

    decision = orchestrator.decide_next_action(wf)
    assert decision.action == "agent"
    assert decision.next_agent == "planner"

    # Medium risk should also route to planner replan.
    article_store.write_artifact("s1", "fact_check", "Overall risk: medium\n", round=1)
    decision2 = orchestrator.decide_next_action(wf)
    assert decision2.action == "agent"
    assert decision2.next_agent == "planner"

    # Low risk should advance to final.
    article_store.write_artifact("s1", "fact_check", "总体风险：low\n", round=1)
    decision3 = orchestrator.decide_next_action(wf)
    assert decision3.action == "agent"
    assert decision3.next_stage == ArticleStage.FINAL_READY


def test_orchestrator_uses_only_explicit_artifacts_and_workflow_state(stack, monkeypatch) -> None:
    """Pin: orchestrator only uses explicit artifacts and workflow state."""
    orchestrator, engine, approval_service, article_store, checkpoint_service, session_manager = stack()

    article_store.write_artifact("s1", "plan", "# Plan\n", round=1)
    wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1)

    mock_get_messages = MagicMock()
    monkeypatch.setattr(session_manager, "get_messages", mock_get_messages)

    orchestrator.decide_next_action(wf)
    mock_get_messages.assert_not_called()


def test_workflow_run_persists_runtime_linkage_per_step(stack) -> None:
    """Pin: each workflow step traces to run_id/session_id/produced_artifacts."""
    provider = FakeProvider(response="done", stop_reason="completed")
    orchestrator, engine, approval_service, article_store, checkpoint_service, session_manager = stack(provider)

    wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.IDEA_RECEIVED)
    wf = orchestrator.step(wf, user_input="test idea")

    assert wf.latest_run_id is not None
    assert len(wf.run_history) == 1
    entry = wf.run_history[0]
    assert entry.run_id == wf.latest_run_id
    assert entry.session_id != ""
    assert entry.agent == "intent_clarifier"
    assert entry.stage == ArticleStage.IDEA_RECEIVED


def test_artifact_index_updated_per_step(stack) -> None:
    """Pin: artifact_index is populated through the public workflow step path."""
    provider = FakeProvider(response="done", stop_reason="completed")
    orchestrator, engine, approval_service, article_store, checkpoint_service, session_manager = stack(provider)

    original_execute_turn = engine.execute_turn

    def execute_turn_and_emit_artifact(run, session, agent_spec):
        completed_run = original_execute_turn(run, session, agent_spec)
        article_store.write_artifact("s1", "intent", "# Intent\nTest article.")
        return completed_run

    engine.execute_turn = execute_turn_and_emit_artifact  # type: ignore[method-assign]

    wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.IDEA_RECEIVED)
    wf = orchestrator.step(wf, user_input="test idea")

    # artifact_index should now contain the produced artifact as a result of step().
    assert len(wf.artifact_index) >= 1
    types = {a.artifact_type for a in wf.artifact_index}
    assert "intent" in types

    # artifact_index entries have proper metadata (not just filenames).
    intent_meta = next(a for a in wf.artifact_index if a.artifact_type == "intent")
    assert intent_meta.produced_by == "intent_clarifier"
    assert intent_meta.run_id == wf.latest_run_id
    assert intent_meta.round is None  # stable artifact


def test_intent_clarifier_completed_output_is_persisted_to_intent_artifact(stack) -> None:
    """Pin: intent clarification text is durable even if the model omits fs_write."""
    provider = FakeProvider(
        response=(
            "intent_status: needs_clarification\n"
            "can_proceed: false\n"
            "questions:\n"
            "- 你希望文章偏入门还是偏实战？\n"
        ),
        stop_reason="completed",
    )
    orchestrator, engine, approval_service, article_store, checkpoint_service, session_manager = stack(provider)

    wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.IDEA_RECEIVED)
    wf = orchestrator.step(wf, user_input="test idea")

    assert wf.status == WorkflowStatus.WAITING_HUMAN
    assert "偏入门还是偏实战" in article_store.read_artifact("s1", "intent")
    assert any(a.artifact_type == "intent" for a in wf.artifact_index)


def test_workflow_recovers_after_restart_from_persisted_state(tmp_path: Path) -> None:
    """Pin: workflow recovers after restart from persisted state + artifacts."""
    base_dir = tmp_path / "runtime"
    article_store = ArticleStore(base_dir=base_dir)
    article_store.write_artifact("s1", "intent", "# Intent\n", round=None)
    article_store.write_artifact("s1", "plan", "# Plan v2\n", round=2)

    wf = ArticleWorkflowRun(
        workflow_run_id="w1",
        slug="s1",
        status=WorkflowStatus.RUNNING,
        stage=ArticleStage.PLAN_READY,
        round=2,
        current_agent="writer",
        latest_run_id="r1",
        session_index={"writer": "sess1"},
        run_history=[
            RunHistoryEntry(
                stage=ArticleStage.IDEA_RECEIVED,
                round=1,
                agent="intent_clarifier",
                run_id="r0",
                session_id="sess0",
                produced_artifacts=["intent.md"],
            ),
        ],
    )

    data = wf.to_dict()
    wf2 = ArticleWorkflowRun.from_dict(data)

    assert wf2.workflow_run_id == "w1"
    assert wf2.stage == ArticleStage.PLAN_READY
    assert wf2.round == 2
    assert wf2.status == WorkflowStatus.RUNNING
    assert wf2.session_index == {"writer": "sess1"}
    assert len(wf2.run_history) == 1
    assert wf2.run_history[0].produced_artifacts == ["intent.md"]

    # Artifacts survive independently.
    assert article_store.artifact_exists("s1", "intent")
    assert article_store.artifact_exists("s1", "plan", round=2)


def test_round_versioned_artifacts_do_not_overwrite_previous_round(tmp_path: Path) -> None:
    """Pin: review fail next round artifacts do not overwrite previous round evidence."""
    article_store = ArticleStore(base_dir=tmp_path)

    article_store.write_artifact("art", "plan", "plan v1", round=1)
    article_store.write_artifact("art", "plan", "plan v2", round=2)
    article_store.write_artifact("art", "draft", "draft v1", round=1)
    article_store.write_artifact("art", "draft", "draft v2", round=2)
    article_store.write_artifact("art", "review", "review v1", round=1)
    article_store.write_artifact("art", "review", "review v2", round=2)

    artifacts = article_store.list_artifacts("art")
    plans = [a for a in artifacts if a.artifact_type == "plan"]
    drafts = [a for a in artifacts if a.artifact_type == "draft"]
    reviews = [a for a in artifacts if a.artifact_type == "review"]

    assert len(plans) == 2
    assert {p.round for p in plans} == {1, 2}
    assert len(drafts) == 2
    assert {d.round for d in drafts} == {1, 2}
    assert len(reviews) == 2
    assert {r.round for r in reviews} == {1, 2}

    # Content is distinct.
    assert article_store.read_artifact("art", "plan", round=1) == "plan v1"
    assert article_store.read_artifact("art", "plan", round=2) == "plan v2"


def test_workflow_checkpoint_resume_keeps_same_workflow_run_id(stack) -> None:
    """Pin: workflow checkpoint resume continues with same workflow_run_id."""
    orchestrator, engine, approval_service, article_store, checkpoint_service, session_manager = stack()

    article_store.write_artifact("s1", "review", "VERDICT: FAIL\n", round=1)
    wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.REVIEW_READY, round=1)

    wf = orchestrator.step(wf)
    assert wf.status == WorkflowStatus.WAITING_CHECKPOINT
    cp_id = wf.active_checkpoint_id

    checkpoint_service.resolve_checkpoint(cp_id, "continue")
    wf = orchestrator.step(wf)

    assert wf.workflow_run_id == "w1"
    assert wf.status == WorkflowStatus.RUNNING
    assert wf.active_checkpoint_id is None
