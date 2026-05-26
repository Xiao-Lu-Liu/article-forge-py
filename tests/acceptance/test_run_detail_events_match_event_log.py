# justification:
#   reason: "initial acceptance test skeleton for M4-T003 event log consistency"
#   design_id: "M4-T003"
#   is_design_change: false
"""Acceptance test for M4-T003: run detail events match event log.

This test verifies that events returned by RuntimeService.get_events
match the event log in chronological order.

test_id: M4-T003
public_entrypoint: RuntimeService.get_events
"""

import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from app.runtime.event_store import EventStore
from app.runtime.models import AgentSpec, Event, Run, Session, SessionStatus
from app.runtime.run_lifecycle import RunLifecycle
from app.runtime.state_store import StateStore
from app.service.runtime_service import RuntimeService


def test_run_detail_events_match_event_log():
    """Run Detail 展示的事件顺序与 event log 一致.

    Observable behavior:
    - events returned by get_events are in chronological order
    - event types match those stored in event log
    - event count matches event log

    This test must NOT:
    - bypass public_entrypoint
    - call private methods
    - reorder events manually
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        base = Path(tmpdir)

        # Setup stores
        state_store = StateStore(base)
        event_store = EventStore(base / "events")

        # Create runtime service
        runtime_service = RuntimeService(state_store, event_store, None, None)

        # Create a session
        session = Session(
            session_id="test-session-events",
            agent_name="test_agent",
            status=SessionStatus.ACTIVE,
        )
        state_store.save_session(session)

        # Create a run
        lifecycle = RunLifecycle(state_store, event_store)
        agent_spec = AgentSpec(
            name="test_agent",
            prompt_template="Test prompt",
            allowed_tools=[],
        )
        run = lifecycle.create(session, agent_spec, "test input")
        run_id = run.run_id

        # lifecycle.create emits run.created event
        retrieved_events = runtime_service.get_events(run_id)
        assert len(retrieved_events) == 1
        assert retrieved_events[0].event_type == "run.created"

        # Mark run started emits run.started event
        run = lifecycle.mark_started(run, session)

        retrieved_events = runtime_service.get_events(run_id)
        assert len(retrieved_events) == 2
        assert retrieved_events[0].event_type == "run.created"
        assert retrieved_events[1].event_type == "run.started"

        # Verify events are in chronological order
        for i in range(len(retrieved_events) - 1):
            assert retrieved_events[i].timestamp <= retrieved_events[i + 1].timestamp
