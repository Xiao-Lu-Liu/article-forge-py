"""M2 integration tests that pin tool-call, approval, and resume behavior.

These tests verify the boundary contracts between RunEngine, ToolRouter,
ApprovalService, and the concrete tools. They exercise the full persistence
path so that behavior is locked against future drift.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.llm.base import LLMProvider, Message, ModelTurnResult, ToolCall
from app.runtime.approval_service import ApprovalService
from app.runtime.approval_store import ApprovalStore
from app.runtime.event_store import EventStore
from app.runtime.models import AgentSpec, ApprovalStatus, RunStatus
from app.runtime.run_engine import RunEngine
from app.runtime.run_lifecycle import RunLifecycle
from app.runtime.session_manager import SessionManager
from app.runtime.state_store import StateStore
from app.runtime.tool_router import ToolRouter
from app.runtime.workspace_manager import WorkspaceManager
from app.service.runtime_service import RuntimeService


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


class FakeProvider(LLMProvider):
    """A deterministic fake LLM for testing tool-call paths."""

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


def _make_engine(
    stores: tuple[StateStore, EventStore, SessionManager],
    tmp_runtime_dir: Path,
    llm_provider: LLMProvider | None = None,
    allowed_tools: list[str] | None = None,
) -> tuple[RunEngine, ApprovalService]:
    """Helper to wire up a RunEngine with ToolRouter and ApprovalService."""
    state_store, event_store, session_manager = stores
    lifecycle = RunLifecycle(state_store, event_store)

    workspace = WorkspaceManager(base_dir=tmp_runtime_dir / "workspace")
    tool_router = ToolRouter(workspace)

    approval_store = ApprovalStore(tmp_runtime_dir)
    approval_service = ApprovalService(
        approval_store=approval_store,
        lifecycle=lifecycle,
        event_store=event_store,
        state_store=state_store,
        on_approved_callback=None,  # Will be set below.
    )

    engine = RunEngine(
        lifecycle=lifecycle,
        session_manager=session_manager,
        llm_provider=llm_provider,
        tool_router=tool_router,
        approval_service=approval_service,
    )

    # Wire the callback so ApprovalService can resume through the engine.
    approval_service._on_approved = lambda run, session, approval: engine.resume_run(
        run, session, AgentSpec(name=run.agent_name, prompt_template="You are a test agent.", allowed_tools=allowed_tools or [])
    )

    return engine, approval_service


class TestFsWriteApprovalPath:
    """Pin: fs_write produces approval request before real write."""

    def test_fs_write_produces_approval_request_before_real_write(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c1",
            tool_name="fs_write",
            arguments={"path": "out.txt", "content": "hello"},
        )
        provider = FakeProvider(tool_calls=[tool_call], stop_reason="tool_call")
        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"]
        )

        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="write it")
        run = engine.execute_turn(run, session, agent)

        # Run must be suspended waiting for approval.
        assert run.status == RunStatus.WAITING_APPROVAL
        # File must NOT have been created yet.
        assert not (tmp_runtime_dir / "workspace" / "out.txt").exists()

        # Event log must contain approval.requested before run.blocked.
        events = event_store.read_all(run.run_id)
        event_types = [e.event_type for e in events]
        assert "approval.requested" in event_types
        assert "run.blocked" in event_types
        approval_idx = event_types.index("approval.requested")
        blocked_idx = event_types.index("run.blocked")
        assert approval_idx < blocked_idx

    def test_run_resumes_after_approval_and_completes_write(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c2",
            tool_name="fs_write",
            arguments={"path": "out.txt", "content": "hello"},
        )
        # First turn returns tool_call; after resume we return completed.
        provider_turns = [
            FakeProvider(tool_calls=[tool_call], stop_reason="tool_call"),
            FakeProvider(response="done", stop_reason="completed"),
        ]

        class MultiTurnProvider(LLMProvider):
            def __init__(self, turns: list[FakeProvider]) -> None:
                self._turns = turns
                self._idx = 0

            def run_turn(
                self,
                messages: list[Message],
                tools: list[dict[str, Any]],
                model: str,
            ) -> ModelTurnResult:
                result = self._turns[self._idx].run_turn(messages, tools, model)
                self._idx += 1
                return result

        provider = MultiTurnProvider(provider_turns)
        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"]
        )

        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="write it")
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.WAITING_APPROVAL
        original_run_id = run.run_id

        # Find the pending approval and approve it.
        pending = approval_service.list_pending()
        assert len(pending) == 1
        approval = pending[0]

        approval_service.resolve(approval.approval_id, ApprovalStatus.APPROVED_ONCE)

        # Reload run state to verify completion.
        reloaded_run = state_store.load_run(run.run_id)
        assert reloaded_run is not None
        assert reloaded_run.status == RunStatus.COMPLETED
        assert reloaded_run.run_id == original_run_id

        # The resumed tool execution must write a tool message bound to the tool_call_id.
        messages = sm.get_messages(session.session_id)
        tool_messages = [m for m in messages if m.get("role") == "tool"]
        assert any(m.get("tool_call_id") == "c2" for m in tool_messages)

        # File must now exist.
        assert (tmp_runtime_dir / "workspace" / "out.txt").read_text(encoding="utf-8") == "hello"

    def test_multi_tool_call_turn_persists_only_pending_call_before_approval(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        first_call = ToolCall(
            call_id="c_multi_1",
            tool_name="fs_write",
            arguments={"path": "brief.md", "content": "brief"},
        )
        second_call = ToolCall(
            call_id="c_multi_2",
            tool_name="fs_write",
            arguments={"path": "plan.md", "content": "plan"},
        )

        class TwoTurnProvider(LLMProvider):
            def __init__(self) -> None:
                self._count = 0

            def run_turn(
                self,
                messages: list[Message],
                tools: list[dict[str, Any]],
                model: str,
            ) -> ModelTurnResult:
                self._count += 1
                if self._count == 1:
                    return ModelTurnResult(
                        assistant_message="write artifacts",
                        tool_calls=[first_call, second_call],
                        stop_reason="tool_call",
                    )
                return ModelTurnResult(assistant_message="done", stop_reason="completed")

        provider = TwoTurnProvider()
        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"]
        )

        agent = AgentSpec(
            name="planner",
            prompt_template="You are a planner.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="go")
        run = engine.execute_turn(run, session, agent)
        assert run.status == RunStatus.WAITING_APPROVAL

        messages_before = sm.get_messages(session.session_id)
        assistant_calls = [
            m for m in messages_before if m.get("role") == "assistant" and isinstance(m.get("tool_calls"), list)
        ]
        assert assistant_calls
        # Regression pin: do not persist unexecuted sibling tool calls in the same assistant record.
        assert assistant_calls[-1]["tool_calls"][0]["id"] == "c_multi_1"
        assert all(
            call["id"] != "c_multi_2"
            for msg in assistant_calls
            for call in msg.get("tool_calls", [])
            if isinstance(call, dict) and "id" in call
        )

        pending = approval_service.list_pending()
        assert len(pending) == 1
        approval_service.resolve(pending[0].approval_id, ApprovalStatus.APPROVED_ONCE)

        reloaded_run = state_store.load_run(run.run_id)
        assert reloaded_run is not None
        assert reloaded_run.status == RunStatus.COMPLETED

        events = event_store.read_all(run.run_id)
        assert not any(e.event_type == "llm.messages.sanitized" for e in events)

    def test_empty_tool_call_id_is_normalized_and_resumable(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="",
            tool_name="fs_write",
            arguments={"path": "out-empty-id.txt", "content": "hello"},
        )
        provider_turns = [
            FakeProvider(tool_calls=[tool_call], stop_reason="tool_call"),
            FakeProvider(response="done", stop_reason="completed"),
        ]

        class MultiTurnProvider(LLMProvider):
            def __init__(self, turns: list[FakeProvider]) -> None:
                self._turns = turns
                self._idx = 0

            def run_turn(
                self,
                messages: list[Message],
                tools: list[dict[str, Any]],
                model: str,
            ) -> ModelTurnResult:
                result = self._turns[self._idx].run_turn(messages, tools, model)
                self._idx += 1
                return result

        provider = MultiTurnProvider(provider_turns)
        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"]
        )
        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="write it")
        run = engine.execute_turn(run, session, agent)
        assert run.status == RunStatus.WAITING_APPROVAL

        pending = approval_service.list_pending()
        assert len(pending) == 1
        approval_service.resolve(pending[0].approval_id, ApprovalStatus.APPROVED_ONCE)

        reloaded_run = state_store.load_run(run.run_id)
        assert reloaded_run is not None
        assert reloaded_run.status == RunStatus.COMPLETED

        messages = sm.get_messages(session.session_id)
        assistant_calls = [
            m for m in messages if m.get("role") == "assistant" and m.get("tool_calls")
        ]
        assert assistant_calls
        normalized_id = assistant_calls[0]["tool_calls"][0]["id"]
        assert isinstance(normalized_id, str) and normalized_id

        tool_messages = [m for m in messages if m.get("role") == "tool"]
        assert any(m.get("tool_call_id") == normalized_id for m in tool_messages)

        events = event_store.read_all(run.run_id)
        assert any(e.event_type == "llm.tool_call_ids.normalized" for e in events)

        assert (tmp_runtime_dir / "workspace" / "out-empty-id.txt").read_text(
            encoding="utf-8"
        ) == "hello"

    def test_resume_ignores_legacy_tool_message_without_tool_call_id(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        """Legacy tool messages without tool_call_id should be sanitized."""
        _, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c-legacy",
            tool_name="fs_write",
            arguments={"path": "out.txt", "content": "hello"},
        )
        provider_turns = [
            FakeProvider(tool_calls=[tool_call], stop_reason="tool_call"),
            FakeProvider(response="done", stop_reason="completed"),
        ]

        class MultiTurnProvider(LLMProvider):
            def __init__(self, turns: list[FakeProvider]) -> None:
                self._turns = turns
                self._idx = 0

            def run_turn(
                self,
                messages: list[Message],
                tools: list[dict[str, Any]],
                model: str,
            ) -> ModelTurnResult:
                result = self._turns[self._idx].run_turn(messages, tools, model)
                self._idx += 1
                return result

        provider = MultiTurnProvider(provider_turns)
        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"]
        )
        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="write it")
        run = engine.execute_turn(run, session, agent)
        assert run.status == RunStatus.WAITING_APPROVAL

        # Inject a legacy malformed tool message from pre-fix sessions.
        sm.add_message(
            session.session_id,
            role="tool",
            content="legacy tool output",
            name="fs_write",
        )
        sm.increment_message_count(session.session_id, delta=1)

        pending = approval_service.list_pending()
        approval_service.resolve(pending[0].approval_id, ApprovalStatus.APPROVED_ONCE)

        events = event_store.read_all(run.run_id)
        assert any(e.event_type == "llm.messages.sanitized" for e in events)

    def test_resume_ignores_orphan_assistant_tool_call_without_tool_reply(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        """Orphan assistant tool_calls from broken history should be sanitized."""
        _, event_store, sm = stores

        provider = FakeProvider(response="done", stop_reason="completed")
        engine, _ = _make_engine(stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"])
        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)

        sm.add_message(
            session.session_id,
            role="assistant",
            content="",
            tool_calls=[
                {
                    "id": "fs_write:0",
                    "type": "function",
                    "function": {"name": "fs_write", "arguments": "{\"path\":\"x\",\"content\":\"y\"}"},
                }
            ],
        )
        sm.increment_message_count(session.session_id, delta=1)

        run = engine.start_run(session, agent, user_input="continue")
        run = engine.execute_turn(run, session, agent)
        assert run.status == RunStatus.COMPLETED

        events = event_store.read_all(run.run_id)
        sanitized_events = [e for e in events if e.event_type == "llm.messages.sanitized"]
        assert sanitized_events
        assert int(sanitized_events[-1].payload.get("dropped_count", 0)) >= 1

    def test_resume_drops_non_contiguous_tool_response_blocks(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        """Tool responses must be contiguous after assistant tool_calls."""
        _, event_store, sm = stores

        provider = FakeProvider(response="done", stop_reason="completed")
        engine, _ = _make_engine(stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"])
        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)

        # Invalid sequence: assistant tool_calls -> user msg -> tool msg
        sm.add_message(
            session.session_id,
            role="assistant",
            content="",
            tool_calls=[
                {
                    "id": "fs_write:0",
                    "type": "function",
                    "function": {"name": "fs_write", "arguments": "{\"path\":\"x\",\"content\":\"y\"}"},
                }
            ],
            reasoning_content="",
        )
        sm.add_message(session.session_id, role="user", content="interrupt")
        sm.add_message(
            session.session_id,
            role="tool",
            content="late tool result",
            name="fs_write",
            tool_call_id="fs_write:0",
        )
        sm.increment_message_count(session.session_id, delta=3)

        run = engine.start_run(session, agent, user_input="continue")
        run = engine.execute_turn(run, session, agent)
        assert run.status == RunStatus.COMPLETED

        events = event_store.read_all(run.run_id)
        sanitized_events = [e for e in events if e.event_type == "llm.messages.sanitized"]
        assert sanitized_events
        assert int(sanitized_events[-1].payload.get("dropped_count", 0)) >= 2

    def test_always_allow_skips_second_approval_in_same_run(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        """Pin: APPROVED_ALWAYS on (fs_write, run_id, path) skips re-approval."""
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c3a",
            tool_name="fs_write",
            arguments={"path": "out.txt", "content": "first"},
        )

        class ThreeTurnProvider(LLMProvider):
            def __init__(self) -> None:
                self._count = 0

            def run_turn(
                self,
                messages: list[Message],
                tools: list[dict[str, Any]],
                model: str,
            ) -> ModelTurnResult:
                self._count += 1
                if self._count == 1:
                    # First turn: triggers approval.
                    return ModelTurnResult(tool_calls=[tool_call], stop_reason="tool_call")
                if self._count == 2:
                    # Second turn (after resume): same tool+path should NOT re-approve.
                    return ModelTurnResult(tool_calls=[tool_call], stop_reason="tool_call")
                return ModelTurnResult(assistant_message="done", stop_reason="completed")

        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, ThreeTurnProvider(), allowed_tools=["fs_write"]
        )

        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="write it")
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.WAITING_APPROVAL
        pending = approval_service.list_pending()
        assert len(pending) == 1

        # Resolve with APPROVED_ALWAYS.
        approval_service.resolve(pending[0].approval_id, ApprovalStatus.APPROVED_ALWAYS)

        # Run should complete without generating a second approval request.
        reloaded_run = state_store.load_run(run.run_id)
        assert reloaded_run is not None
        assert reloaded_run.status == RunStatus.COMPLETED

        # Only ONE approval.requested event must exist.
        events = event_store.read_all(run.run_id)
        approval_events = [e for e in events if e.event_type == "approval.requested"]
        assert len(approval_events) == 1

        # File content should reflect the second (directly-approved) write.
        # Because the same tool call is executed twice with the same path,
        # the second overwrite wins.
        assert (tmp_runtime_dir / "workspace" / "out.txt").read_text(encoding="utf-8") == "first"

    def test_run_does_not_continue_after_rejection(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c3",
            tool_name="fs_write",
            arguments={"path": "out.txt", "content": "hello"},
        )
        provider = FakeProvider(tool_calls=[tool_call], stop_reason="tool_call")
        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"]
        )

        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="write it")
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.WAITING_APPROVAL

        pending = approval_service.list_pending()
        approval_service.resolve(pending[0].approval_id, ApprovalStatus.DENIED)

        reloaded_run = state_store.load_run(run.run_id)
        assert reloaded_run is not None
        assert reloaded_run.status == RunStatus.FAILED
        assert not (tmp_runtime_dir / "workspace" / "out.txt").exists()

    def test_ask_agent_can_update_pending_fs_write_then_approve_writes_updated_content(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        first_tool_call = ToolCall(
            call_id="c_update",
            tool_name="fs_write",
            arguments={"path": "out.txt", "content": "old content"},
        )

        class ThreeTurnProvider(LLMProvider):
            def __init__(self) -> None:
                self._count = 0

            def run_turn(
                self,
                messages: list[Message],
                tools: list[dict[str, Any]],
                model: str,
            ) -> ModelTurnResult:
                self._count += 1
                if self._count == 1:
                    return ModelTurnResult(tool_calls=[first_tool_call], stop_reason="tool_call")
                if self._count == 2:
                    return ModelTurnResult(
                        assistant_message="I updated the pending content.",
                        tool_calls=[
                            ToolCall(
                                call_id="ask_update_1",
                                tool_name="update_pending_tool_call",
                                arguments={
                                    "target_tool_call_id": "c_update",
                                    "updated_arguments": {
                                        "path": "out.txt",
                                        "content": "new content from ask-agent",
                                    },
                                    "reason": "User requested a revised draft before approval.",
                                },
                            )
                        ],
                        stop_reason="tool_call",
                    )
                return ModelTurnResult(assistant_message="done", stop_reason="completed")

        provider = ThreeTurnProvider()
        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"]
        )
        runtime_service = RuntimeService(
            state_store=state_store,
            event_store=event_store,
            approval_store=ApprovalStore(tmp_runtime_dir),
            approval_service=approval_service,
            run_engine=engine,
            session_manager=sm,
        )

        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="write it")
        run = engine.execute_turn(run, session, agent)
        assert run.status == RunStatus.WAITING_APPROVAL

        pending = approval_service.list_pending()
        assert len(pending) == 1
        approval = pending[0]

        ask_result = runtime_service.ask_agent_before_approval(
            approval.approval_id,
            "Please revise content before I approve.",
        )
        assert ask_result["updated_pending"] is True

        updated_approval = runtime_service.get_approval(approval.approval_id)
        assert updated_approval is not None
        assert updated_approval.payload.get("content") == "new content from ask-agent"

        approval_service.resolve(approval.approval_id, ApprovalStatus.APPROVED_ONCE)
        reloaded_run = state_store.load_run(run.run_id)
        assert reloaded_run is not None
        assert reloaded_run.status == RunStatus.COMPLETED

        assert (tmp_runtime_dir / "workspace" / "out.txt").read_text(encoding="utf-8") == "new content from ask-agent"

    def test_ask_agent_chat_is_appended_to_pending_fs_write_without_structured_update(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        first_tool_call = ToolCall(
            call_id="c_chat",
            tool_name="fs_write",
            arguments={"path": "intent.md", "content": "original intent"},
        )

        class AskChatProvider(LLMProvider):
            def __init__(self) -> None:
                self._count = 0

            def run_turn(
                self,
                messages: list[Message],
                tools: list[dict[str, Any]],
                model: str,
            ) -> ModelTurnResult:
                self._count += 1
                if self._count == 1:
                    return ModelTurnResult(tool_calls=[first_tool_call], stop_reason="tool_call")
                if self._count == 2:
                    return ModelTurnResult(
                        assistant_message="Use the practical implementation angle.",
                        stop_reason="completed",
                    )
                return ModelTurnResult(assistant_message="done", stop_reason="completed")

        provider = AskChatProvider()
        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"]
        )
        runtime_service = RuntimeService(
            state_store=state_store,
            event_store=event_store,
            approval_store=ApprovalStore(tmp_runtime_dir),
            approval_service=approval_service,
            run_engine=engine,
            session_manager=sm,
        )

        agent = AgentSpec(
            name="intent_clarifier",
            prompt_template="You are an intent clarifier.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="clarify")
        run = engine.execute_turn(run, session, agent)
        assert run.status == RunStatus.WAITING_APPROVAL

        approval = approval_service.list_pending()[0]
        ask_result = runtime_service.ask_agent_before_approval(
            approval.approval_id,
            "我选择实战方向。",
        )
        assert ask_result["updated_pending"] is True

        updated_approval = runtime_service.get_approval(approval.approval_id)
        assert updated_approval is not None
        updated_content = str(updated_approval.payload.get("content"))
        assert "original intent" in updated_content
        assert "我选择实战方向。" in updated_content
        assert "Use the practical implementation angle." in updated_content

        approval_service.resolve(approval.approval_id, ApprovalStatus.APPROVED_ONCE)

        written = (tmp_runtime_dir / "workspace" / "intent.md").read_text(encoding="utf-8")
        assert "我选择实战方向。" in written
        assert "Use the practical implementation angle." in written


class TestHumanInputPath:
    """Pin: human_input triggers WAITING_HUMAN and can be resumed."""

    def test_human_input_sets_run_to_waiting_human(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        """human_input tool call suspends the run for business-layer wait."""
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c_human",
            tool_name="human_input",
            arguments={"prompt": "Please confirm the plan."},
        )
        provider = FakeProvider(tool_calls=[tool_call], stop_reason="tool_call")
        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["human_input"]
        )

        agent = AgentSpec(
            name="orchestrator",
            prompt_template="You are an orchestrator.",
            allowed_tools=["human_input"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="go")
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.WAITING_HUMAN
        # No approval request should be generated.
        assert approval_service.list_pending() == []
        # Event log must contain run.blocked with reason waiting_human.
        events = event_store.read_all(run.run_id)
        blocked_events = [e for e in events if e.event_type == "run.blocked"]
        assert len(blocked_events) == 1
        assert blocked_events[0].payload["reason"] == "waiting_human"

    def test_human_input_can_be_resumed_after_human_response(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        """After human_input, injecting a user message and resuming completes the run."""
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c_human2",
            tool_name="human_input",
            arguments={"prompt": "What should I write?"},
        )

        class TwoTurnProvider(LLMProvider):
            def __init__(self) -> None:
                self._count = 0

            def run_turn(
                self,
                messages: list[Message],
                tools: list[dict[str, Any]],
                model: str,
            ) -> ModelTurnResult:
                self._count += 1
                if self._count == 1:
                    return ModelTurnResult(tool_calls=[tool_call], stop_reason="tool_call")
                return ModelTurnResult(assistant_message="got it", stop_reason="completed")

        engine, _ = _make_engine(
            stores, tmp_runtime_dir, TwoTurnProvider(), allowed_tools=["human_input"]
        )

        agent = AgentSpec(
            name="orchestrator",
            prompt_template="You are an orchestrator.",
            allowed_tools=["human_input"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="go")
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.WAITING_HUMAN
        original_run_id = run.run_id

        run = engine.resume_with_human_response(run, session, agent, "Write about Python.")

        assert run.status == RunStatus.COMPLETED
        assert run.run_id == original_run_id

        # Session history should contain: system, user (input), tool, user (human response), assistant
        history = sm.get_messages(session.session_id)
        roles = [m["role"] for m in history]
        assert "tool" in roles
        assert "user" in roles
        # Verify the human response is in history.
        user_msgs = [m for m in history if m["role"] == "user"]
        assert any("Python" in m["content"] for m in user_msgs)


class ToolResultProvider(LLMProvider):
    """Provider that echoes back the last tool result as assistant message."""

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str,
    ) -> ModelTurnResult:
        # Look for the most recent tool message and echo it.
        for m in reversed(messages):
            if m.role == "tool":
                return ModelTurnResult(assistant_message=f"Tool said: {m.content}", stop_reason="completed")
        return ModelTurnResult(assistant_message="ok", stop_reason="completed")


class TestToolResultInSession:
    """Pin: tool result is written back to session history."""

    def test_tool_result_in_history_with_multiturn(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        data_file = tmp_runtime_dir / "workspace" / "data.txt"
        data_file.parent.mkdir(parents=True, exist_ok=True)
        data_file.write_text("secret", encoding="utf-8")

        class TwoTurnProvider(LLMProvider):
            def __init__(self) -> None:
                self._count = 0

            def run_turn(
                self,
                messages: list[Message],
                tools: list[dict[str, Any]],
                model: str,
            ) -> ModelTurnResult:
                self._count += 1
                if self._count == 1:
                    return ModelTurnResult(
                        tool_calls=[ToolCall(call_id="c5", tool_name="fs_read", arguments={"path": "data.txt"})],
                        stop_reason="tool_call",
                    )
                return ModelTurnResult(assistant_message="got it", stop_reason="completed")

        engine, _ = _make_engine(
            stores, tmp_runtime_dir, TwoTurnProvider(), allowed_tools=["fs_read"]
        )

        agent = AgentSpec(
            name="reader",
            prompt_template="You are a reader.",
            allowed_tools=["fs_read"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="read it")
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.COMPLETED

        history = sm.get_messages(session.session_id)
        roles = [m["role"] for m in history]
        assert "tool" in roles
        tool_msg = [m for m in history if m["role"] == "tool"][0]
        assert "secret" in tool_msg["content"]


class TestRunResumesFromSameRunId:
    """Pin: resumed run continues from the same run_id."""

    def test_run_resumes_from_same_run_id_not_new_run(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c6",
            tool_name="fs_write",
            arguments={"path": "out.txt", "content": "x"},
        )

        class TwoTurnProvider(LLMProvider):
            def __init__(self) -> None:
                self._count = 0

            def run_turn(
                self,
                messages: list[Message],
                tools: list[dict[str, Any]],
                model: str,
            ) -> ModelTurnResult:
                self._count += 1
                if self._count == 1:
                    return ModelTurnResult(tool_calls=[tool_call], stop_reason="tool_call")
                return ModelTurnResult(assistant_message="done", stop_reason="completed")

        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, TwoTurnProvider(), allowed_tools=["fs_write"]
        )

        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="write")
        original_run_id = run.run_id
        run = engine.execute_turn(run, session, agent)

        assert run.status == RunStatus.WAITING_APPROVAL
        pending = approval_service.list_pending()
        approval_service.resolve(pending[0].approval_id, ApprovalStatus.APPROVED_ONCE)

        reloaded_run = state_store.load_run(original_run_id)
        assert reloaded_run is not None
        assert reloaded_run.run_id == original_run_id
        assert reloaded_run.status == RunStatus.COMPLETED

        # Event log must contain run.resumed, not a second run.created.
        events = event_store.read_all(original_run_id)
        event_types = [e.event_type for e in events]
        assert "run.resumed" in event_types
        assert event_types.count("run.created") == 1


class TestAppendFirstOnApprovalPath:
    """Pin: approval.requested event precedes WAITING_APPROVAL state on disk."""

    def test_append_first_on_approval_path(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c7",
            tool_name="fs_write",
            arguments={"path": "out.txt", "content": "y"},
        )
        provider = FakeProvider(tool_calls=[tool_call], stop_reason="tool_call")
        engine, _ = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"]
        )

        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="write")
        run = engine.execute_turn(run, session, agent)

        # Reconstruct from disk (simulate crash recovery).
        reloaded_run = state_store.load_run(run.run_id)
        reloaded_events = event_store.read_all(run.run_id)

        assert reloaded_run is not None
        assert reloaded_run.status == RunStatus.WAITING_APPROVAL
        assert any(e.event_type == "approval.requested" for e in reloaded_events)


class TestApprovalRecordsQueryable:
    """Pin: approvals for a workflow run can be queried independently."""

    def test_approval_records_queryable_per_workflow_run(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c8",
            tool_name="fs_write",
            arguments={"path": "a.txt", "content": "1"},
        )
        provider = FakeProvider(tool_calls=[tool_call], stop_reason="tool_call")
        engine, approval_service = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_write"]
        )

        agent = AgentSpec(
            name="writer",
            prompt_template="You are a writer.",
            allowed_tools=["fs_write"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="write")
        run = engine.execute_turn(run, session, agent)

        approvals = approval_service.list_for_run(run.run_id)
        assert len(approvals) == 1
        assert approvals[0].status == ApprovalStatus.PENDING
        assert approvals[0].scope == "fs_write"


class TestReadOutsideWhitelist:
    """Pin: reads outside the workspace whitelist are blocked."""

    def test_read_outside_whitelist_is_blocked(
        self,
        stores: tuple[StateStore, EventStore, SessionManager],
        tmp_runtime_dir: Path,
    ) -> None:
        state_store, event_store, sm = stores
        tool_call = ToolCall(
            call_id="c9",
            tool_name="fs_read",
            arguments={"path": "../../secret.txt"},
        )
        provider = FakeProvider(tool_calls=[tool_call], stop_reason="tool_call")
        engine, _ = _make_engine(
            stores, tmp_runtime_dir, provider, allowed_tools=["fs_read"]
        )

        agent = AgentSpec(
            name="reader",
            prompt_template="You are a reader.",
            allowed_tools=["fs_read"],
        )
        session = sm.create_session(agent_name=agent.name)
        run = engine.start_run(session, agent, user_input="read")
        run = engine.execute_turn(run, session, agent)

        # Tool execution error should mark run as FAILED.
        assert run.status == RunStatus.FAILED
        assert run.last_error is not None
        assert "outside" in run.last_error or "Path" in run.last_error
