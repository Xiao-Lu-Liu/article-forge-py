"""Runtime service: business operations for runtime state queries.

Provides a service layer interface for querying runs, events, and approvals.
This is the only entry point that CLI and UI should use for runtime operations.
"""

from __future__ import annotations

from app.runtime.approval_service import ApprovalService
from app.runtime.approval_store import ApprovalStore
from app.runtime.event_store import EventStore
from app.runtime.models import (
    AgentSpec,
    ApprovalRequest,
    ApprovalStatus,
    Event,
    Run,
    RunStatus,
    Session,
)
from app.runtime.run_engine import RunEngine
from app.runtime.session_manager import SessionManager
from app.runtime.state_store import StateStore
from app.workflows.article.spec import ACTORS


class RuntimeService:
    """Service layer for runtime state queries.

    Responsibilities:
    - Query run details
    - Query event history
    - List and resolve approvals

    Not responsible for:
    - Run execution (RunEngine handles that)
    - Session management (SessionManager handles that)
    """

    def __init__(
        self,
        state_store: StateStore,
        event_store: EventStore,
        approval_store: ApprovalStore,
        approval_service: ApprovalService,
        run_engine: RunEngine | None = None,
        session_manager: SessionManager | None = None,
    ) -> None:
        self._state_store = state_store
        self._event_store = event_store
        self._approval_store = approval_store
        self._approval_service = approval_service
        self._run_engine = run_engine
        self._session_manager = session_manager

    def get_run(self, run_id: str) -> Run | None:
        """Get a run by its id.

        Args:
            run_id: The run id

        Returns:
            The Run if found, None otherwise
        """
        return self._state_store.load_run(run_id)

    def list_runs(self) -> list[Run]:
        """List all runs.

        Returns:
            List of all Run objects
        """
        run_ids = self._state_store.list_runs()
        runs = []
        for run_id in run_ids:
            run = self._state_store.load_run(run_id)
            if run is not None:
                runs.append(run)
        runs.sort(key=lambda r: r.created_at)
        return runs

    def get_session(self, session_id: str) -> Session | None:
        """Get a session by its id."""
        return self._state_store.load_session(session_id)

    def get_events(self, run_id: str) -> list[Event]:
        """Get all events for a run.

        Args:
            run_id: The run id

        Returns:
            List of events in chronological order
        """
        return self._event_store.read_all(run_id)

    def list_pending_approvals(self) -> list[ApprovalRequest]:
        """List all pending approval requests.

        Returns:
            List of pending ApprovalRequest objects
        """
        return self._approval_store.list_pending()

    def resolve_approval(
        self,
        approval_id: str,
        status: ApprovalStatus,
        feedback: str | None = None,
    ) -> ApprovalRequest:
        """Resolve an approval request.

        Args:
            approval_id: The approval id
            status: The resolution status (APPROVED_ONCE, APPROVED_ALWAYS, DENIED)
            feedback: Optional feedback message

        Returns:
            The updated ApprovalRequest

        Raises:
            ValueError: If the approval doesn't exist or is not pending
        """
        return self._approval_service.resolve(approval_id, status, feedback)

    def get_approval(self, approval_id: str) -> ApprovalRequest | None:
        """Get an approval request by its id.

        Args:
            approval_id: The approval id

        Returns:
            The ApprovalRequest if found, None otherwise
        """
        return self._approval_store.load(approval_id)

    def list_approvals_for_run(self, run_id: str) -> list[ApprovalRequest]:
        """List all approvals for a given run.

        Args:
            run_id: The run id

        Returns:
            List of ApprovalRequest objects for the run
        """
        return self._approval_store.list_for_run(run_id)

    def submit_human_response(self, run_id: str, response: str) -> Run:
        """Submit a human answer to a run waiting on human_input and resume it."""
        if self._run_engine is None or self._session_manager is None:
            raise ValueError("RuntimeService is not configured for run resumption.")

        run = self._state_store.load_run(run_id)
        if run is None:
            raise ValueError(f"Run not found: {run_id}")
        if run.status != RunStatus.WAITING_HUMAN:
            raise ValueError(f"Run is not waiting for human input: status is {run.status.value}")

        session = self._state_store.load_session(run.session_id)
        if session is None:
            raise ValueError(f"Session not found: {run.session_id}")

        agent_spec = AgentSpec(
            name=run.agent_name,
            prompt_template=f"Continue the {run.agent_name} run using the human response.",
            allowed_tools=["fs_read", "fs_write", "human_input", "web_search"],
        )
        return self._run_engine.resume_with_human_response(
            run,
            session,
            agent_spec,
            response,
        )

    def ask_agent_before_approval(self, approval_id: str, message: str) -> dict[str, object]:
        """Send a message to the current agent while approval remains pending."""
        if self._run_engine is None:
            raise ValueError("RuntimeService is not configured for run interaction.")

        approval = self._approval_store.load(approval_id)
        if approval is None:
            raise ValueError(f"Approval not found: {approval_id}")
        if approval.status != ApprovalStatus.PENDING:
            raise ValueError(f"Approval is not pending: {approval.status.value}")

        run = self._state_store.load_run(approval.run_id)
        if run is None:
            raise ValueError(f"Run not found: {approval.run_id}")
        if run.status != RunStatus.WAITING_APPROVAL:
            raise ValueError(f"Run is not waiting approval: {run.status.value}")

        session = self._state_store.load_session(approval.session_id)
        if session is None:
            raise ValueError(f"Session not found: {approval.session_id}")

        actor = ACTORS.get(run.agent_name)
        allowed_tools = actor.allowed_tools if actor else ["fs_read", "fs_write", "human_input", "web_search"]
        agent_spec = AgentSpec(
            name=run.agent_name,
            prompt_template=(
                f"You are continuing the {run.agent_name} run while waiting for tool approval. "
                "Answer the user's question and do not execute tool calls."
            ),
            allowed_tools=allowed_tools,
        )
        return self._run_engine.ask_while_waiting_approval(
            run,
            session,
            agent_spec,
            approval_id,
            message,
        )
