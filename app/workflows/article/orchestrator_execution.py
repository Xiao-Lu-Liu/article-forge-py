"""Execution engine for the article workflow orchestrator.

Handles agent run lifecycle: session creation, prompt building, run execution,
and workflow state finalization after a runtime run completes.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable

from app.runtime.models import Run, RunStatus, Session
from app.workflows.article.checkpoint_policy import CheckpointReason
from app.workflows.article.models import (
    ArticleStage,
    ArticleWorkflowRun,
    RunHistoryEntry,
    WorkflowStatus,
)
from app.workflows.article.orchestrator_decisions import OrchestratorDecision
from app.workflows.article.stages import should_increment_round

if TYPE_CHECKING:
    from app.llm.base import LLMProvider
    from app.runtime.run_engine import RunEngine
    from app.runtime.session_manager import SessionManager
    from app.storage.article_store import ArticleStore
    from app.workflows.article.input import ArticleWorkflowInput
    from app.workflows.article.orchestrator_decisions import DecisionEngine
    from app.workflows.article.orchestrator_prompts import PromptBuilder
    from app.workflows.article.orchestrator_replan import ReplanEngine
    from app.workflows.article.orchestrator_runtime import AgentRuntime


class ExecutionEngine:
    """Execute agent steps and finalize workflow state after runs complete."""

    def __init__(
        self,
        run_engine: RunEngine,
        session_manager: SessionManager,
        article_store: ArticleStore,
        agent_runtime: AgentRuntime,
        prompt_builder: PromptBuilder,
        replan_engine: ReplanEngine,
        llm_provider: LLMProvider | None = None,
        progress_callback: Callable[[ArticleWorkflowRun], None] | None = None,
    ) -> None:
        self._run_engine = run_engine
        self._session_manager = session_manager
        self._article_store = article_store
        self._agent_runtime = agent_runtime
        self._prompt_builder = prompt_builder
        self._replan_engine = replan_engine
        self._llm = llm_provider
        self._progress_callback = progress_callback

    def execute_agent_step(
        self,
        workflow_run: ArticleWorkflowRun,
        decision: OrchestratorDecision,
        user_input: str,
        article_input: ArticleWorkflowInput | None = None,
    ) -> ArticleWorkflowRun:
        """Execute a single agent step and return the updated workflow run."""
        agent_name = decision.next_agent
        if agent_name is None:
            return self._agent_runtime.mark_blocked_or_failed(
                workflow_run,
                action="fail",
                reason="No agent specified.",
            )

        evaluator_agents = {"contract_validator", "reviewer", "fact_checker"}
        session_id = workflow_run.session_index.get(agent_name)
        if session_id and agent_name not in evaluator_agents:
            session = self._session_manager.get_session(session_id)
            if session is None:
                session = self._agent_runtime.create_agent_session(workflow_run, agent_name)
        else:
            session = self._agent_runtime.create_agent_session(workflow_run, agent_name)

        execution_workflow_run = self._workflow_run_for_agent_execution(
            workflow_run,
            decision,
        )
        preadvanced_for_execution = execution_workflow_run is not workflow_run
        if (
            agent_name == "planner"
            and execution_workflow_run.stage == ArticleStage.PLAN_READY
            and execution_workflow_run.round > 1
        ):
            _, events = self._replan_engine.ensure_fix_contract_for_round(execution_workflow_run)
            for ev in events:
                self._agent_runtime.emit_event(
                    ev["event_type"],
                    workflow_run.latest_run_id or "",
                    "",
                    ev,
                )

        created, event_payload = self._prompt_builder.ensure_series_context(
            execution_workflow_run, article_input
        )
        if created and event_payload:
            self._agent_runtime.emit_event(
                "workflow.series_context.generated",
                workflow_run.latest_run_id or "",
                "",
                event_payload,
            )

        if article_input:
            agent_spec = self._agent_runtime.build_agent_spec(
                agent_name,
                slug=article_input.slug,
                raw_idea=article_input.raw_idea,
                target_reader=article_input.target_reader,
                article_type=article_input.article_type,
                source_materials=article_input.source_materials,
                constraints=article_input.constraints,
                round=execution_workflow_run.round,
                workflow_run=execution_workflow_run,
            )
        else:
            agent_spec = self._agent_runtime.build_agent_spec(
                agent_name,
                slug=execution_workflow_run.slug,
                raw_idea=user_input or "",
                round=execution_workflow_run.round,
                workflow_run=execution_workflow_run,
            )

        run_input = self._prompt_builder.build_run_input(
            execution_workflow_run,
            agent_name,
            user_input,
            article_input,
            contract_exists_fn=self._replan_engine.effective_contract_exists,
            contract_revision_allowed=execution_workflow_run.contract_revision_allowed,
        )

        run = self._run_engine.start_run(session, agent_spec, run_input)
        if agent_name != "intent_clarifier":
            workflow_run.human_feedback = None
        workflow_run.latest_run_id = run.run_id
        workflow_run.current_agent = agent_name
        workflow_run.status = WorkflowStatus.STEPPING
        if preadvanced_for_execution:
            workflow_run.stage = execution_workflow_run.stage
            workflow_run.round = execution_workflow_run.round
            workflow_run.plan_validation_round = execution_workflow_run.plan_validation_round
            workflow_run.plan_approved = execution_workflow_run.plan_approved
            workflow_run.contract_revision_allowed = execution_workflow_run.contract_revision_allowed
        workflow_run.updated_at = datetime.now(timezone.utc)
        if self._progress_callback:
            self._progress_callback(workflow_run)

        run = self._run_engine.execute_turn(run, session, agent_spec)

        workflow_run.latest_run_id = run.run_id
        workflow_run.current_agent = agent_name
        workflow_run.status = WorkflowStatus.RUNNING

        if run.status == RunStatus.WAITING_APPROVAL:
            return workflow_run

        if run.status == RunStatus.FAILED:
            return self._agent_runtime.mark_blocked_or_failed(
                workflow_run,
                action="fail",
                reason=f"Agent {agent_name} run failed: {run.last_error}",
            )

        return self.finalize_completed_agent_run(
            workflow_run=workflow_run,
            run=run,
            session=session,
            next_stage=None if preadvanced_for_execution else decision.next_stage,
        )

    @staticmethod
    def _workflow_run_for_agent_execution(
        workflow_run: ArticleWorkflowRun,
        decision: OrchestratorDecision,
    ) -> ArticleWorkflowRun:
        """Return the workflow view agents should execute against."""
        if (
            decision.action == "agent"
            and decision.next_agent == "planner"
            and decision.next_stage == ArticleStage.PLAN_READY
            and should_increment_round(workflow_run.stage, decision.next_stage)
        ):
            return replace(
                workflow_run,
                stage=ArticleStage.PLAN_READY,
                round=workflow_run.round + 1,
                plan_validation_round=0,
                plan_approved=False,
                contract_revision_allowed=False,
            )
        return workflow_run

    def infer_next_stage_after_completed_run(
        self,
        workflow_run: ArticleWorkflowRun,
        run: Run,
        decision_engine: DecisionEngine,
    ) -> ArticleStage | None:
        """Infer the original decision's next stage for approval-resumed runs."""
        if run.agent_name == "planner" and workflow_run.stage == ArticleStage.PLAN_READY:
            return ArticleStage.PLAN_READY
        if run.agent_name == "contract_validator" and workflow_run.stage == ArticleStage.PLAN_READY:
            return ArticleStage.PLAN_READY
        if run.agent_name == "fact_checker" and workflow_run.stage == ArticleStage.REVIEW_READY:
            return ArticleStage.FACT_CHECK_READY
        if run.agent_name == "finalizer":
            return ArticleStage.FINAL_READY

        decision = decision_engine.decide_next_action(workflow_run)
        if decision.action == "agent" and decision.next_agent == run.agent_name:
            return decision.next_stage
        return None

    def finalize_completed_agent_run(
        self,
        workflow_run: ArticleWorkflowRun,
        run: Run,
        session: Session,
        next_stage: ArticleStage | None,
        decision_engine: DecisionEngine | None = None,
    ) -> ArticleWorkflowRun:
        """Apply workflow side effects after an agent runtime run completes."""
        if run.status == RunStatus.WAITING_APPROVAL:
            workflow_run.status = WorkflowStatus.RUNNING
            return workflow_run

        if run.status == RunStatus.FAILED:
            return self._agent_runtime.mark_blocked_or_failed(
                workflow_run,
                action="fail",
                reason=f"Agent {run.agent_name} run failed: {run.last_error}",
            )

        if run.status != RunStatus.COMPLETED:
            workflow_run.status = WorkflowStatus.RUNNING
            return workflow_run

        if any(entry.run_id == run.run_id for entry in workflow_run.run_history):
            workflow_run.status = WorkflowStatus.RUNNING
            workflow_run.updated_at = datetime.now(timezone.utc)
            return workflow_run

        workflow_run.latest_run_id = run.run_id
        workflow_run.current_agent = run.agent_name
        workflow_run.status = WorkflowStatus.RUNNING

        agent_name = run.agent_name
        self._agent_runtime.persist_completed_agent_output_if_missing(
            workflow_run, agent_name, run.output_ref or ""
        )

        self._agent_runtime.update_artifact_index(workflow_run, agent_name)
        if agent_name == "intent_clarifier":
            self._finalize_intent_clarifier(workflow_run, run, session, next_stage)
            if workflow_run.status == WorkflowStatus.WAITING_HUMAN:
                return workflow_run

        if (
            agent_name == "planner"
            and workflow_run.stage == ArticleStage.PLAN_READY
        ):
            try:
                self._article_store.delete_artifact(
                    workflow_run.slug, "plan_validation", round=workflow_run.round
                )
            except FileNotFoundError:
                pass

        history_stage = workflow_run.stage

        missing = self._required_output_artifact_missing_decision(workflow_run, agent_name)
        if not missing:
            if next_stage is not None:
                workflow_run.stage = next_stage
            elif decision_engine is not None:
                inferred = self.infer_next_stage_after_completed_run(
                    workflow_run, run, decision_engine
                )
                if inferred is not None:
                    workflow_run.stage = inferred

        workflow_run.run_history.append(
            RunHistoryEntry(
                stage=history_stage,
                round=workflow_run.round,
                agent=agent_name,
                run_id=run.run_id,
                session_id=session.session_id,
                produced_artifacts=[
                    a.artifact_type for a in workflow_run.artifact_index
                ],
            )
        )
        workflow_run.updated_at = datetime.now(timezone.utc)
        if missing:
            return self._agent_runtime.mark_blocked_or_failed(
                workflow_run,
                action="block",
                reason=missing.reason
                or missing.checkpoint_prompt
                or "Required artifact missing after agent completed.",
            )
        return workflow_run

    def _finalize_intent_clarifier(
        self,
        workflow_run: ArticleWorkflowRun,
        run: Run,
        session: Session,
        next_stage: ArticleStage | None,
    ) -> None:
        from app.workflows.article.intent_clarification import (
            extract_intent_clarification_prompt,
            extract_intent_protocol_metadata,
            has_intent_structured_block,
        )

        content = self._agent_runtime.read_intent_content(workflow_run, run.output_ref or "")
        metadata = extract_intent_protocol_metadata(content)
        workflow_run.intent_protocol_version = metadata.get("protocol_version")
        workflow_run.recommended_option_id = metadata.get("recommended_option_id")
        if metadata:
            self._agent_runtime.emit_event(
                "workflow.intent.protocol.parsed",
                run.run_id,
                session.session_id,
                {
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "slug": workflow_run.slug,
                    "protocol_version": workflow_run.intent_protocol_version,
                    "intent_status": metadata.get("intent_status"),
                    "can_proceed": metadata.get("can_proceed"),
                    "recommended_option_id": workflow_run.recommended_option_id,
                },
            )
        elif has_intent_structured_block(content):
            self._agent_runtime.emit_event(
                "workflow.intent.protocol.invalid",
                run.run_id,
                session.session_id,
                {
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "slug": workflow_run.slug,
                },
            )

        prompt = extract_intent_clarification_prompt(content)
        if prompt:
            workflow_run.clarification_round += 1
            workflow_run.human_prompt = prompt
            max_rounds = max(1, workflow_run.max_clarification_rounds)
            if workflow_run.clarification_round > max_rounds:
                selected = (workflow_run.selected_option_id or "").strip()
                recommended = (workflow_run.recommended_option_id or "").strip()
                chosen = selected or recommended
                if chosen or workflow_run.human_feedback:
                    if chosen:
                        auto_note = (
                            f"Auto-selected direction on max clarification round: {chosen}"
                        )
                    else:
                        auto_note = (
                            "Auto-proceeded on max clarification round based on human feedback."
                        )
                    if workflow_run.human_feedback:
                        workflow_run.human_feedback = (
                            f"{workflow_run.human_feedback}\n\n{auto_note}"
                        )
                    else:
                        workflow_run.human_feedback = auto_note
                    workflow_run.human_prompt = None
                    if next_stage:
                        workflow_run.stage = next_stage
                    self._agent_runtime.emit_event(
                        "workflow.intent.autoproceed.on_max_round",
                        run.run_id,
                        session.session_id,
                        {
                            "workflow_run_id": workflow_run.workflow_run_id,
                            "slug": workflow_run.slug,
                            "chosen_option": chosen or "human_feedback",
                        },
                    )
                else:
                    self._agent_runtime.mark_blocked_or_failed(
                        workflow_run,
                        action="block",
                        reason="Intent clarification exceeded max rounds without a selectable option.",
                    )
            else:
                workflow_run.status = WorkflowStatus.WAITING_HUMAN

    def _required_output_artifact_missing_decision(
        self,
        workflow_run: ArticleWorkflowRun,
        agent_name: str,
    ) -> OrchestratorDecision | None:
        if agent_name == "planner":
            return self._planner_required_artifacts_missing_decision(workflow_run)

        artifact_type = self._agent_runtime.required_output_artifact_type(agent_name)
        if artifact_type is None:
            return None

        round_num = self._agent_runtime.required_output_round(workflow_run, artifact_type)
        if self._article_store.artifact_exists(workflow_run.slug, artifact_type, round=round_num):
            return None

        from app.workflows.article.artifact_paths import artifact_file_name, artifact_relative_path

        return OrchestratorDecision(
            action="block",
            checkpoint_reason=CheckpointReason.REQUIRED_ARTIFACT_MISSING.value,
            reason=(
                f"{agent_name} completed but did not write "
                f"{artifact_file_name(artifact_type, round_num)}. "
                f"Required path: "
                f"{artifact_relative_path(workflow_run.slug, artifact_type, round_num)}."
            ),
        )

    def _planner_required_artifacts_missing_decision(
        self,
        workflow_run: ArticleWorkflowRun,
    ) -> OrchestratorDecision | None:
        from app.workflows.article.artifact_paths import artifact_relative_path

        if workflow_run.stage == ArticleStage.PLAN_READY:
            if self._replan_engine.effective_contract_exists(workflow_run.slug, workflow_run.round):
                return None
            return OrchestratorDecision(
                action="block",
                checkpoint_reason=CheckpointReason.REQUIRED_ARTIFACT_MISSING.value,
                reason=(
                    "planner completed but the workflow still has no contract artifact. "
                    f"Required path: "
                    f"{artifact_relative_path(workflow_run.slug, 'contract', workflow_run.round)}."
                ),
            )

        if workflow_run.stage not in {ArticleStage.RESEARCH_READY, ArticleStage.BRIEF_READY}:
            return None

        missing: list[str] = []
        for artifact_type, round_num in (
            ("brief", None),
            ("plan", workflow_run.round),
            ("contract", workflow_run.round),
        ):
            if not self._article_store.artifact_exists(workflow_run.slug, artifact_type, round=round_num):
                missing.append(artifact_relative_path(workflow_run.slug, artifact_type, round_num))

        if not missing:
            return None

        return OrchestratorDecision(
            action="block",
            checkpoint_reason=CheckpointReason.REQUIRED_ARTIFACT_MISSING.value,
            reason=(
                "planner completed but did not write all required planning artifacts. "
                f"Missing required paths: {', '.join(missing)}."
            ),
        )
