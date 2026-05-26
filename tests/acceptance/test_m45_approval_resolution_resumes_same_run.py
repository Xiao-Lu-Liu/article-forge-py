"""Acceptance test for M45-T005: approval resolution resumes same run.

test_id: M45-T005
public_entrypoint: RuntimeService.resolve_approval
"""

from pathlib import Path

from app.runtime.approval_service import ApprovalService
from app.runtime.approval_store import ApprovalStore
from app.runtime.event_store import EventStore
from app.runtime.models import AgentSpec, ApprovalStatus
from app.runtime.run_lifecycle import RunLifecycle
from app.runtime.session_manager import SessionManager
from app.runtime.state_store import StateStore
from app.service.runtime_service import RuntimeService


def test_approval_resolution_resumes_same_run(tmp_path: Path):
    """approval approve 后必须触发同一 run_id 的恢复路径。"""
    state_store = StateStore(tmp_path)
    event_store = EventStore(tmp_path / "events")
    approval_store = ApprovalStore(tmp_path)
    lifecycle = RunLifecycle(state_store, event_store)
    session_manager = SessionManager(state_store)
    resumed: list[str] = []

    approval_service = ApprovalService(
        approval_store=approval_store,
        lifecycle=lifecycle,
        event_store=event_store,
        state_store=state_store,
        on_approved_callback=lambda run, session, approval: resumed.append(run.run_id),
    )
    runtime_service = RuntimeService(
        state_store,
        event_store,
        approval_store,
        approval_service,
    )

    agent = AgentSpec(name="writer", prompt_template="write", allowed_tools=["fs_write"])
    session = session_manager.create_session(agent_name=agent.name)
    run = lifecycle.create(session, agent, "write")
    approval = approval_service.request_approval(
        run=run,
        session=session,
        scope="fs_write",
        title="Write draft",
        reason="Need to write draft artifact",
        payload={"path": "articles/example/draft-v1.md"},
    )

    resolved = runtime_service.resolve_approval(
        approval.approval_id,
        ApprovalStatus.APPROVED_ONCE,
    )

    assert resolved.run_id == run.run_id
    assert resumed == [run.run_id]
