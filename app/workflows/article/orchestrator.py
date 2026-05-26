"""Article workflow orchestrator.

Decides the next agent, checkpoint, or terminal action based solely on
workflow state and explicit artifacts. Does not read session transcripts.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable

from app.llm.base import LLMProvider
from app.runtime.event_store import EventStore
from app.runtime.models import AgentSpec, Run, Session
from app.runtime.run_engine import RunEngine
from app.runtime.session_manager import SessionManager
from app.storage.article_store import ArticleStore
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.models import (
    ArticleStage,
    ArticleWorkflowRun,
    WorkflowStatus,
)
from app.workflows.article.orchestrator_decisions import DecisionEngine, OrchestratorDecision
from app.workflows.article.orchestrator_execution import ExecutionEngine
from app.workflows.article.orchestrator_prompts import PromptBuilder
from app.workflows.article.orchestrator_replan import ReplanEngine
from app.workflows.article.orchestrator_runtime import AgentRuntime
from app.workflows.article.model_routing import ModelRoutingService

if TYPE_CHECKING:
    from app.workflows.article.input import ArticleWorkflowInput
    from app.workflows.article.skills.service import SkillService


# Re-export for backward compatibility.
__all__ = ["ArticleOrchestrator", "OrchestratorDecision"]


class ArticleOrchestrator:
    """Drives one ArticleWorkflowRun from creation to completion.

    Responsibilities:
    - Decide the next action based on workflow state and explicit artifacts.
    - Execute agent runs through the Runtime RunEngine.
    - Manage per-agent session tracking.
    - Record run history and artifact index.

    Not responsible for:
    - Stage transition rules (stages module).
    - Artifact storage details (ArticleStore).
    - Checkpoint persistence (CheckpointService).
    """

    def __init__(
        self,
        run_engine: RunEngine,
        session_manager: SessionManager,
        article_store: ArticleStore,
        checkpoint_service: CheckpointService,
        llm_provider: LLMProvider | None = None,
        progress_callback: Callable[[ArticleWorkflowRun], None] | None = None,
        event_store: EventStore | None = None,
        skill_service: "SkillService | None" = None,
        model_routing_service: ModelRoutingService | None = None,
    ) -> None:
        self._run_engine = run_engine
        self._session_manager = session_manager
        self._article_store = article_store
        self._checkpoint_service = checkpoint_service
        self._llm = llm_provider
        self._progress_callback = progress_callback
        self._event_store = event_store
        self._skill_service = skill_service
        self._model_routing_service = model_routing_service

        # Sub-modules --------------------------------------------------
        self._prompt_builder = PromptBuilder(article_store)
        self._replan_engine = ReplanEngine(article_store)
        self._agent_runtime = AgentRuntime(
            session_manager=session_manager,
            checkpoint_service=checkpoint_service,
            article_store=article_store,
            event_store=event_store,
            skill_service=skill_service,
            model_routing_service=model_routing_service,
        )
        self._decision_engine = DecisionEngine(
            article_store=article_store,
            agent_runtime=self._agent_runtime,
            replan_engine=self._replan_engine,
        )
        self._execution_engine = ExecutionEngine(
            run_engine=run_engine,
            session_manager=session_manager,
            article_store=article_store,
            agent_runtime=self._agent_runtime,
            prompt_builder=self._prompt_builder,
            replan_engine=self._replan_engine,
            llm_provider=llm_provider,
            progress_callback=progress_callback,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def step(
        self,
        workflow_run: ArticleWorkflowRun,
        user_input: str = "",
        article_input: "ArticleWorkflowInput | None" = None,
    ) -> ArticleWorkflowRun:
        """Execute one workflow step.

        Args:
            workflow_run: The workflow run to step.
            user_input: Optional user input (e.g. raw idea or checkpoint feedback).
            article_input: Optional article workflow input for prompt injection.
                If not provided, only user_input is used.

        Returns:
            The updated workflow_run. Caller should persist it.
        """
        if workflow_run.status == WorkflowStatus.WAITING_CHECKPOINT:
            return self._agent_runtime.handle_checkpoint_resolution(workflow_run)

        if workflow_run.status in (WorkflowStatus.BLOCKED, WorkflowStatus.COMPLETED, WorkflowStatus.FAILED):
            return workflow_run

        decision = self.decide_next_action(workflow_run)
        self._agent_runtime.emit_event(
            "workflow.decision.made",
            workflow_run.latest_run_id or "",
            "",
            {
                "workflow_run_id": workflow_run.workflow_run_id,
                "slug": workflow_run.slug,
                "from_stage": workflow_run.stage.value,
                "round": workflow_run.round,
                "action": decision.action,
                "next_agent": decision.next_agent,
                "next_stage": decision.next_stage.value if decision.next_stage else None,
                "checkpoint_reason": decision.checkpoint_reason,
                "reason": decision.reason,
            },
        )

        if decision.action == "agent":
            return self._execution_engine.execute_agent_step(
                workflow_run, decision, user_input, article_input
            )
        if decision.action == "checkpoint":
            return self._agent_runtime.create_checkpoint_step(workflow_run, decision)
        if decision.action == "complete":
            return self._agent_runtime.mark_completed(workflow_run)
        if decision.action in ("block", "fail"):
            return self._agent_runtime.mark_blocked_or_failed(
                workflow_run,
                action=decision.action,
                reason=decision.reason or "",
            )

        return workflow_run

    def decide_next_action(self, workflow_run: ArticleWorkflowRun) -> OrchestratorDecision:
        """Pure decision logic based on workflow state and explicit artifacts."""
        return self._decision_engine.decide_next_action(workflow_run)

    def infer_next_stage_after_completed_run(
        self,
        workflow_run: ArticleWorkflowRun,
        run: Run,
    ) -> ArticleStage | None:
        """Infer the original decision's next stage for approval-resumed runs."""
        return self._execution_engine.infer_next_stage_after_completed_run(
            workflow_run, run, self._decision_engine
        )

    def finalize_completed_agent_run(
        self,
        workflow_run: ArticleWorkflowRun,
        run: Run,
        session: Session,
        next_stage: ArticleStage | None,
    ) -> ArticleWorkflowRun:
        """Apply workflow side effects after an agent runtime run completes."""
        return self._execution_engine.finalize_completed_agent_run(
            workflow_run, run, session, next_stage, self._decision_engine
        )

    # ------------------------------------------------------------------
    # Thin wrappers for tests / backward compat
    # ------------------------------------------------------------------

    def _build_run_input(
        self,
        workflow_run: ArticleWorkflowRun,
        agent_name: str,
        user_input: str,
        article_input: "ArticleWorkflowInput | None",
    ) -> str:
        return self._prompt_builder.build_run_input(
            workflow_run,
            agent_name,
            user_input,
            article_input,
            contract_exists_fn=self._replan_engine.effective_contract_exists,
            contract_revision_allowed=workflow_run.contract_revision_allowed,
        )

    def _build_agent_spec(
        self,
        agent_name: str,
        *,
        slug: str,
        raw_idea: str,
        target_reader: str | None = None,
        article_type: str | None = None,
        source_materials: str | None = None,
        constraints: str | None = None,
        round: int | None = None,
        workflow_run: ArticleWorkflowRun | None = None,
    ) -> AgentSpec:
        return self._agent_runtime.build_agent_spec(
            agent_name,
            slug=slug,
            raw_idea=raw_idea,
            target_reader=target_reader,
            article_type=article_type,
            source_materials=source_materials,
            constraints=constraints,
            round=round,
            workflow_run=workflow_run,
        )

    def _create_checkpoint_step(
        self,
        workflow_run: ArticleWorkflowRun,
        decision: OrchestratorDecision,
    ) -> ArticleWorkflowRun:
        return self._agent_runtime.create_checkpoint_step(workflow_run, decision)

    def _handle_checkpoint_resolution(
        self,
        workflow_run: ArticleWorkflowRun,
    ) -> ArticleWorkflowRun:
        return self._agent_runtime.handle_checkpoint_resolution(workflow_run)

    @staticmethod
    def _workflow_run_for_agent_execution(
        workflow_run: ArticleWorkflowRun,
        decision: OrchestratorDecision,
    ) -> ArticleWorkflowRun:
        return ExecutionEngine._workflow_run_for_agent_execution(
            workflow_run, decision
        )

    def _ensure_series_context(
        self,
        workflow_run: ArticleWorkflowRun,
        article_input: "ArticleWorkflowInput | None",
    ) -> None:
        created, event_payload = self._prompt_builder.ensure_series_context(
            workflow_run, article_input
        )
        if created and event_payload:
            self._agent_runtime.emit_event(
                "workflow.series_context.generated",
                workflow_run.latest_run_id or "",
                "",
                event_payload,
            )
