# justification:
#   reason: "initial acceptance test skeleton for M4-T005 approve once vs always"
#   design_id: "M4-T005"
#   is_design_change: false
"""Acceptance test for M4-T005: CLI approve once vs always different behavior.

This test verifies that the --always flag produces different behavior
than the default once-only approval.

test_id: M4-T005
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


def test_cli_approve_once_vs_always_different_behavior():
    """Default approval creates APPROVED_ONCE, --always creates APPROVED_ALWAYS.

    Observable behavior:
    - default approval creates APPROVED_ONCE resolution
    - --always approval creates APPROVED_ALWAYS resolution
    - subsequent tool calls with same tool name behave differently based on resolution type

    This test must NOT:
    - bypass public_entrypoint
    - call private methods
    - manually set approval resolution type
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        base = Path(tmpdir)

        # Setup runtime services
        state_store = StateStore(base)
        event_store = EventStore(base / "events")
        approval_store = ApprovalStore(base)
        lifecycle = RunLifecycle(state_store, event_store)

        approval_service = ApprovalService(
            approval_store=approval_store,
            lifecycle=lifecycle,
            event_store=event_store,
            state_store=state_store,
        )

        runtime_service = RuntimeService(
            state_store, event_store, approval_store, approval_service
        )

        # Create session and run
        session = Session(
            session_id="test-session-once",
            agent_name="test_agent",
            status=SessionStatus.ACTIVE,
        )
        state_store.save_session(session)

        agent_spec = AgentSpec(
            name="test_agent",
            prompt_template="Test prompt",
            allowed_tools=["fs_write"],
        )

        run = lifecycle.create(session, agent_spec, "test input")
        run = lifecycle.mark_waiting_approval(run, session, approval_id="once-approval")

        # Test 1: Default approval (once)
        approval_once = approval_service.request_approval(
            run=run,
            session=session,
            scope="fs_write",
            title="Test Once",
            reason="Testing once approval",
            payload={"path": "/tmp/test1.txt"},
        )

        resolved_once = runtime_service.resolve_approval(
            approval_once.approval_id, ApprovalStatus.APPROVED_ONCE
        )
        assert resolved_once.status == ApprovalStatus.APPROVED_ONCE

        # Create second approval for always test
        run2 = lifecycle.create(session, agent_spec, "test input 2")
        run2 = lifecycle.mark_waiting_approval(run2, session, approval_id="always-approval")

        approval_always = approval_service.request_approval(
            run=run2,
            session=session,
            scope="fs_write",
            title="Test Always",
            reason="Testing always approval",
            payload={"path": "/tmp/test2.txt"},
        )

        # Test 2: --always approval
        resolved_always = runtime_service.resolve_approval(
            approval_always.approval_id, ApprovalStatus.APPROVED_ALWAYS
        )
        assert resolved_always.status == ApprovalStatus.APPROVED_ALWAYS

        # Verify the two resolutions are different
        assert resolved_once.status != resolved_always.status

        # Verify subsequent behavior is different via is_always_allowed check
        # APPROVED_ALWAYS should be cached, APPROVED_ONCE should not
        resource_key = "/tmp/test2.txt"

        # Once approval: is_always_allowed should return False for any subsequent call
        is_always_after_once = approval_service.is_always_allowed(
            "fs_write", run.run_id, "/tmp/test1.txt"
        )
        assert is_always_after_once is False, "APPROVED_ONCE should NOT be cached as always allowed"

        # Always approval: is_always_allowed should return True for subsequent calls
        is_always_after_always = approval_service.is_always_allowed(
            "fs_write", run2.run_id, resource_key
        )
        assert is_always_after_always is True, "APPROVED_ALWAYS should be cached as always allowed"

        # Verify the key difference: same resource on same run
        # With APPROVED_ALWAYS, subsequent tool calls bypass approval
        # With APPROVED_ONCE, subsequent tool calls still require approval
