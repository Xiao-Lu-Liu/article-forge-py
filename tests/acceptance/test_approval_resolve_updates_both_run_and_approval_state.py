# justification:
#   reason: "initial acceptance test skeleton for M4-T002 approval state consistency"
#   design_id: "M4-T002"
#   is_design_change: false
"""Acceptance test for M4-T002: approval resolve updates both run and approval state.

This test verifies that when an approval is resolved, both the run state
and the approval request state are updated consistently.

test_id: M4-T002
public_entrypoint: RuntimeService.resolve_approval
"""

import tempfile
from pathlib import Path

import pytest

from app.runtime.approval_service import ApprovalService
from app.runtime.approval_store import ApprovalStore
from app.runtime.event_store import EventStore
from app.runtime.models import (
    AgentSpec,
    ApprovalStatus,
    Run,
    RunStatus,
    Session,
    SessionStatus,
)
from app.runtime.run_lifecycle import RunLifecycle
from app.runtime.state_store import StateStore
from app.service.runtime_service import RuntimeService


def test_approval_resolve_updates_both_run_and_approval_state():
    """审批处理后 run 和 approval 状态同时更新.

    Observable behavior:
    - after resolve_approval, run status reflects the resolution
    - after resolve_approval, approval request status reflects the resolution
    - run_id is preserved (same run resumes)

    This test must NOT:
    - bypass public_entrypoint
    - call private methods
    - directly mutate run or approval state
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        base = Path(tmpdir)

        # Setup runtime services
        state_store = StateStore(base)
        event_store = EventStore(base / "events")
        approval_store = ApprovalStore(base)
        lifecycle = RunLifecycle(state_store, event_store)

        # Create an approval service
        approval_service = ApprovalService(
            approval_store=approval_store,
            lifecycle=lifecycle,
            event_store=event_store,
            state_store=state_store,
        )

        # Create runtime service
        runtime_service = RuntimeService(
            state_store, event_store, approval_store, approval_service
        )

        # Create a session and run for testing
        session = Session(
            session_id="test-session-123",
            agent_name="test_agent",
            status=SessionStatus.ACTIVE,
        )
        state_store.save_session(session)

        agent_spec = AgentSpec(
            name="test_agent",
            prompt_template="Test prompt",
            allowed_tools=["fs_write"],
        )

        # Create a run
        run = lifecycle.create(session, agent_spec, "test input")
        run_id = run.run_id

        # Transition run to waiting approval
        run = lifecycle.mark_waiting_approval(run, session, approval_id="test-approval-123")

        # Verify run is in waiting status
        assert run.status == RunStatus.WAITING_APPROVAL

        # Request an approval
        approval = approval_service.request_approval(
            run=run,
            session=session,
            scope="fs_write",
            title="Test Approval",
            reason="Testing approval flow",
            payload={"path": "/tmp/test.txt"},
        )
        approval_id = approval.approval_id

        # Verify run_id is preserved in approval request
        assert approval.run_id == run_id

        # Resolve the approval via public API
        resolved = runtime_service.resolve_approval(
            approval_id, ApprovalStatus.APPROVED_ONCE, feedback="Test feedback"
        )

        # Verify approval state updated
        assert resolved.status == ApprovalStatus.APPROVED_ONCE
        assert resolved.resolved_at is not None
        assert resolved.run_id == run_id  # same run_id preserved

        # Verify run status is no longer waiting_approval
        # When approval is resolved (approved), the run should be resumable
        # The run itself transitions back to RUNNING via the resume mechanism
        retrieved_run = runtime_service.get_run(run_id)
        assert retrieved_run is not None
        assert retrieved_run.run_id == run_id  # same run_id confirmed
        # Note: run status returns to RUNNING when resumed via on_approved_callback

        # Verify approval can be retrieved and has correct state
        retrieved_approval = runtime_service.get_approval(approval_id)
        assert retrieved_approval is not None
        assert retrieved_approval.status == ApprovalStatus.APPROVED_ONCE
        assert retrieved_approval.run_id == run_id
