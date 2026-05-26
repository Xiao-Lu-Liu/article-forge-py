"""M1 integration tests that pin Runtime skeleton behavior.

These tests verify the boundary contracts between Session, Run, EventStore,
and StateStore. They exercise the full persistence path so that behavior
is locked against future drift.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from app.runtime.models import AgentSpec, RunStatus, SessionStatus
from app.runtime.event_store import EventStore
from app.runtime.state_store import StateStore
from app.runtime.session_manager import SessionManager
from app.runtime.registry import AgentRegistry
from app.runtime.run_engine import RunEngine
from app.runtime.run_lifecycle import RunLifecycle
from app.llm.base import LLMProvider, Message, ModelTurnResult


@pytest.fixture
def tmp_runtime_dir(tmp_path: Path) -> Path:
    """Provide a clean directory for each test."""
    return tmp_path / "runtime"


@pytest.fixture
def stores(tmp_runtime_dir: Path) -> tuple[StateStore, EventStore, SessionManager]:
    """Fresh state, event stores and session manager backed by the temp directory."""
    state_store = StateStore(tmp_runtime_dir)
    event_store = EventStore(tmp_runtime_dir / "events")
    session_manager = SessionManager(state_store)
    return state_store, event_store, session_manager


class TestSessionIdentityAndRecovery:
    """Pin: Session identity survives reload and is isolated by id."""

    def test_session_reloaded_with_same_id(self, stores: tuple[StateStore, EventStore, SessionManager]) -> None:
        state_store, _, sm = stores

        original = sm.create_session(agent_name="test-agent")
        loaded = sm.get_session(original.session_id)

        assert loaded is not None
        assert loaded.session_id == original.session_id
        assert loaded.agent_name == original.agent_name
        assert loaded.status == SessionStatus.IDLE

    def test_session_survives_store_reinstantiation(
        self, tmp_runtime_dir: Path
    ) -> None:
        """Simulate restart by creating a new StateStore against the same dir."""
        sm1 = SessionManager(StateStore(tmp_runtime_dir))
        original = sm1.create_session(agent_name="survivor")

        # New process: fresh store instance, same directory
        sm2 = SessionManager(StateStore(tmp_runtime_dir))
        loaded = sm2.get_session(original.session_id)

        assert loaded is not None
        assert loaded.session_id == original.session_id
        assert loaded.agent_name == "survivor"


class TestSessionMessageHistory:
    """Pin: Session message history is durable and reloadable."""

    def test_messages_survive_reload(self, stores: tuple[StateStore, EventStore, SessionManager]) -> None:
        _, _, sm = stores
        session = sm.create_session(agent_name=" historian")
        sm.add_message(session.session_id, "user", "hello")
        sm.add_message(session.session_id, "assistant", "hi there")

        # Simulate restart: new SessionManager, same directory
        sm2 = SessionManager(stores[0])
        messages = sm2.get_messages(session.session_id)

        assert len(messages) == 2
        assert messages[0]["role"] == "user"
        assert messages[0]["content"] == "hello"
        assert messages[1]["role"] == "assistant"
        assert messages[1]["content"] == "hi there"

    def test_empty_messages_return_empty_list(self, stores: tuple[StateStore, EventStore, SessionManager]) -> None:
        _, _, sm = stores
        session = sm.create_session(agent_name="silent")
        assert sm.get_messages(session.session_id) == []


class TestRunEventOrdering:
    """Pin: Run lifecycle events are emitted in a fixed order."""

    def test_run_events_ordered_created_started_completed(
        self, stores: tuple[StateStore, EventStore, SessionManager]
    ) -> None:
        state_store, event_store, sm = stores
        registry = AgentRegistry()
        engine = RunEngine(RunLifecycle(state_store, event_store), sm)

        agent = AgentSpec(name="ping", prompt_template="You are a ping agent.")
        registry.register(agent)

        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="ping")
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.COMPLETED

        events = event_store.read_all(run.run_id)
        event_types = [e.event_type for e in events]

        assert event_types == [
            "run.created",
            "run.started",
            "message.added",
            "run.completed",
        ]

    def test_run_events_include_session_linkage(
        self, stores: tuple[StateStore, EventStore, SessionManager]
    ) -> None:
        state_store, event_store, sm = stores
        registry = AgentRegistry()
        engine = RunEngine(RunLifecycle(state_store, event_store), sm)

        agent = AgentSpec(name="linker", prompt_template="You are a linker.")
        registry.register(agent)

        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="go")
        engine.execute_turn(run, session, agent)

        events = event_store.read_all(run.run_id)
        for event in events:
            assert event.session_id == session.session_id
            assert event.run_id == run.run_id


class TestRunRecovery:
    """Pin: Run state can be recovered from disk independently of in-memory objects."""

    def test_run_recovers_after_state_store_reinstantiation(
        self, tmp_runtime_dir: Path
    ) -> None:
        sm1 = SessionManager(StateStore(tmp_runtime_dir))
        event_store1 = EventStore(tmp_runtime_dir / "events")
        agent = AgentSpec(name="recover", prompt_template="Recover me.")
        registry = AgentRegistry()
        registry.register(agent)
        engine1 = RunEngine(RunLifecycle(StateStore(tmp_runtime_dir), event_store1), sm1)

        session = sm1.create_session(agent_name=agent.name)
        run = engine1.start_run(session, agent, user_input="test")
        run = engine1.execute_turn(run, session, agent)

        # Simulate restart
        state_store2 = StateStore(tmp_runtime_dir)
        loaded_run = state_store2.load_run(run.run_id)
        assert loaded_run is not None
        assert loaded_run.run_id == run.run_id
        assert loaded_run.status == RunStatus.COMPLETED
        assert loaded_run.session_id == session.session_id

        # Event log must also survive
        event_store2 = EventStore(tmp_runtime_dir / "events")
        events = event_store2.read_all(run.run_id)
        assert len(events) == 4


class TestSessionIsolation:
    """Pin: Sessions do not leak context into each other."""

    def test_sessions_have_independent_message_counts(
        self, stores: tuple[StateStore, EventStore, SessionManager]
    ) -> None:
        state_store, _, sm = stores

        s1 = sm.create_session(agent_name="a1")
        s2 = sm.create_session(agent_name="a2")

        sm.increment_message_count(s1.session_id, delta=3)
        sm.increment_message_count(s2.session_id, delta=7)

        reloaded1 = sm.get_session(s1.session_id)
        reloaded2 = sm.get_session(s2.session_id)

        assert reloaded1 is not None
        assert reloaded2 is not None
        assert reloaded1.message_count == 3
        assert reloaded2.message_count == 7

    def test_sessions_have_independent_message_history(
        self, stores: tuple[StateStore, EventStore, SessionManager]
    ) -> None:
        _, _, sm = stores
        s1 = sm.create_session(agent_name="a1")
        s2 = sm.create_session(agent_name="a2")

        sm.add_message(s1.session_id, "user", "msg-for-s1")
        sm.add_message(s2.session_id, "user", "msg-for-s2")

        assert sm.get_messages(s1.session_id) == [{"role": "user", "content": "msg-for-s1"}]
        assert sm.get_messages(s2.session_id) == [{"role": "user", "content": "msg-for-s2"}]


class FakeProvider(LLMProvider):
    """A deterministic fake LLM for testing the success path."""

    def __init__(self, response: str = "hello from fake") -> None:
        self.response = response

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str,
    ) -> ModelTurnResult:
        return ModelTurnResult(
            assistant_message=self.response,
            stop_reason="completed",
        )


class TestMinimumTurnIntegration:
    """Pin: A full minimal turn creates session, run, events, and persisted output."""

    def test_minimum_turn_no_llm_configured(
        self, stores: tuple[StateStore, EventStore, SessionManager]
    ) -> None:
        """M1 skeleton: without an LLM provider the run completes as a no-op."""
        state_store, event_store, sm = stores
        registry = AgentRegistry()
        engine = RunEngine(RunLifecycle(state_store, event_store), sm, llm_provider=None)

        agent = AgentSpec(name="noop", prompt_template="You are a no-op agent.")
        registry.register(agent)

        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="hello")
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.COMPLETED
        assert run.output_ref == ""

        events = event_store.read_all(run.run_id)
        assert len(events) == 4
        assert events[0].event_type == "run.created"
        assert events[1].event_type == "run.started"
        assert events[2].event_type == "message.added"
        assert events[3].event_type == "run.completed"

    def test_successful_turn_with_fake_provider(
        self, stores: tuple[StateStore, EventStore, SessionManager]
    ) -> None:
        """The real M1 success path: provider returns assistant_message."""
        state_store, event_store, sm = stores
        engine = RunEngine(
            RunLifecycle(state_store, event_store), sm, llm_provider=FakeProvider("fake output")
        )
        agent = AgentSpec(name="real", prompt_template="You are real.")

        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="do it")
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.COMPLETED
        assert run.output_ref == "fake output"

        events = event_store.read_all(run.run_id)
        event_types = [e.event_type for e in events]
        assert event_types == [
            "run.created",
            "run.started",
            "llm.request.started",
            "llm.response.received",
            "message.added",
            "run.completed",
        ]

        # message.added carries the assistant output
        request_event = events[2]
        assert request_event.payload["agent_name"] == "real"
        assert request_event.payload["model"] == "provider_default"
        assert request_event.payload["message_count"] == 2

        response_event = events[3]
        assert response_event.payload["stop_reason"] == "completed"
        assert response_event.payload["assistant_message_chars"] == len("fake output")

        msg_event = events[4]
        assert msg_event.payload["role"] == "assistant"
        assert msg_event.payload["content"] == "fake output"

        # Session history must include both user input and assistant reply
        history = sm.get_messages(session.session_id)
        assert len(history) == 2
        assert history[0]["role"] == "user"
        assert history[0]["content"] == "do it"
        assert history[1]["role"] == "assistant"
        assert history[1]["content"] == "fake output"

    def test_failed_turn_records_error_event(
        self, stores: tuple[StateStore, EventStore, SessionManager]
    ) -> None:
        """A provider that raises must produce run.failed with the error captured."""
        state_store, event_store, sm = stores

        class BrokenProvider(LLMProvider):
            def run_turn(self, messages, tools, model):
                raise RuntimeError("provider down")

        engine = RunEngine(
            RunLifecycle(state_store, event_store), sm, llm_provider=BrokenProvider()
        )
        agent = AgentSpec(name="broken", prompt_template="Broken.")
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="go")
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.FAILED
        assert run.last_error is not None
        assert "provider down" in run.last_error

        events = event_store.read_all(run.run_id)
        event_types = [e.event_type for e in events]
        assert event_types == [
            "run.created",
            "run.started",
            "llm.request.started",
            "llm.request.failed",
            "run.failed",
        ]
        assert events[3].payload["error"] == "RuntimeError: provider down"

    def test_append_first_contract_on_failure_path(
        self, stores: tuple[StateStore, EventStore, SessionManager]
    ) -> None:
        """If the run ends in FAILED, the run.failed event must exist before state says FAILED."""
        state_store, event_store, sm = stores

        class BrokenProvider(LLMProvider):
            def run_turn(self, messages, tools, model):
                raise RuntimeError("boom")

        engine = RunEngine(
            RunLifecycle(state_store, event_store), sm, llm_provider=BrokenProvider()
        )
        agent = AgentSpec(name="boom", prompt_template="Boom.")
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="x")
        run = engine.execute_turn(run, session, agent)

        # Reconstruct from disk (simulate crash recovery)
        reloaded_run = state_store.load_run(run.run_id)
        reloaded_events = event_store.read_all(run.run_id)

        # The terminal event must be present whenever the terminal state is present.
        assert reloaded_run is not None
        assert reloaded_run.status == RunStatus.FAILED
        assert any(e.event_type == "run.failed" for e in reloaded_events)
