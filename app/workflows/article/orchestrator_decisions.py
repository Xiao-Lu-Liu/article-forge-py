"""Decision engine for the article workflow orchestrator.

Encapsulates all branching decision logic: plan-ready, review-ready,
research-ready, fact-check-ready, and final-ready stage decisions.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import TYPE_CHECKING, Literal

from app.workflows.article.artifact_paths import artifact_file_name
from app.workflows.article.artifact_paths import artifact_relative_path
from app.workflows.article.checkpoint_policy import CheckpointReason
from app.workflows.article.models import ArticleStage, ArticleWorkflowRun
from app.workflows.article.spec import ROUND_POLICY
from app.workflows.article.stages import MAX_ROUNDS_DEFAULT

if TYPE_CHECKING:
    from app.storage.article_store import ArticleStore
    from app.workflows.article.orchestrator_replan import ReplanEngine
    from app.workflows.article.orchestrator_runtime import AgentRuntime


@dataclass
class OrchestratorDecision:
    """Structured output from the orchestrator decision logic."""

    action: Literal["agent", "checkpoint", "complete", "block", "fail"]
    next_agent: str | None = None
    next_stage: ArticleStage | None = None
    checkpoint_reason: str | None = None
    checkpoint_prompt: str | None = None
    reason: str | None = None


# Stage -> next agent mapping for non-branching stages.
_STAGE_AGENT_MAP: dict[ArticleStage, str] = {
    ArticleStage.IDEA_RECEIVED: "intent_clarifier",
    ArticleStage.INTENT_READY: "researcher",
    ArticleStage.RESEARCH_READY: "planner",
    ArticleStage.BRIEF_READY: "planner",
    ArticleStage.PLAN_READY: "writer",
    ArticleStage.DRAFT_READY: "reviewer",
    ArticleStage.FACT_CHECK_READY: "fact_checker",
}


class DecisionEngine:
    """Pure decision logic based on workflow state and explicit artifacts.

    Does not interact with the runtime or filesystem beyond the article_store.
    """

    def __init__(
        self,
        article_store: ArticleStore,
        agent_runtime: AgentRuntime,
        replan_engine: ReplanEngine,
    ) -> None:
        self._article_store = article_store
        self._agent_runtime = agent_runtime
        self._replan_engine = replan_engine

    def decide_next_action(self, workflow_run: ArticleWorkflowRun) -> OrchestratorDecision:
        """Route to the appropriate stage-specific decision method."""
        stage = workflow_run.stage

        if stage == ArticleStage.PLAN_READY:
            return self._decide_at_plan_ready(workflow_run)
        if stage == ArticleStage.REVIEW_READY:
            return self._decide_after_review(workflow_run)
        if stage == ArticleStage.RESEARCH_READY:
            return self._decide_after_research(workflow_run)
        if stage == ArticleStage.FACT_CHECK_READY:
            return self._decide_after_fact_check(workflow_run)
        if stage == ArticleStage.FINAL_READY:
            return self._decide_after_final_ready(workflow_run)

        # Non-branching stages map directly to an agent.
        agent_name = _STAGE_AGENT_MAP.get(stage)
        if agent_name:
            next_stage = self.infer_next_stage(stage)
            return OrchestratorDecision(
                action="agent",
                next_agent=agent_name,
                next_stage=next_stage,
            )

        return OrchestratorDecision(action="fail", reason=f"Unrecognized stage: {stage.value}")

    @staticmethod
    def infer_next_stage(current_stage: ArticleStage) -> ArticleStage | None:
        """Infer the single next stage for non-branching transitions."""
        from app.workflows.article.stages import get_allowed_next_stages

        allowed = get_allowed_next_stages(current_stage)
        if len(allowed) == 1:
            return next(iter(allowed))
        return None

    # ------------------------------------------------------------------
    # Stage-specific decisions
    # ------------------------------------------------------------------

    def _decide_at_plan_ready(self, workflow_run: ArticleWorkflowRun) -> OrchestratorDecision:
        """Decide next action at PLAN_READY stage with contract-first logic."""
        slug = workflow_run.slug
        round_num = workflow_run.round

        if not self._replan_engine.effective_contract_exists(slug, round_num):
            self._agent_runtime.emit_event(
                "workflow.contract.missing",
                workflow_run.latest_run_id or "",
                "",
                {
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "slug": slug,
                    "round": round_num,
                },
            )
            return OrchestratorDecision(
                action="agent",
                next_agent="planner",
                next_stage=ArticleStage.PLAN_READY,
                reason="Contract missing for this round; return to planner.",
            )

        self._agent_runtime.emit_event(
            "workflow.contract.generated",
            workflow_run.latest_run_id or "",
            "",
            {
                "workflow_run_id": workflow_run.workflow_run_id,
                "slug": slug,
                "round": round_num,
            },
        )

        if self._replan_engine.requires_carryover_mapping(workflow_run):
            ok, events = self._replan_engine.ensure_fix_contract_for_round(workflow_run)
            for ev in events:
                self._agent_runtime.emit_event(
                    ev["event_type"],
                    workflow_run.latest_run_id or "",
                    "",
                    ev,
                )
            if not ok:
                return OrchestratorDecision(
                    action="checkpoint",
                    checkpoint_reason=CheckpointReason.PLAN_CARRYOVER_SOURCE_MISSING.value,
                    checkpoint_prompt=(
                        f"Round {round_num} replan needs previous diagnostics, but the system "
                        f"could not build {artifact_file_name('fix_contract', round_num)} from "
                        f"{artifact_file_name('review', round_num - 1)} and "
                        f"{artifact_file_name('fact_check', round_num - 1)}. Please restore those artifacts or rerun "
                        "the previous review/fact-check step."
                    ),
                )

           # The code snippet is checking if an artifact with the given `slug` and type "plan" exists
           # in the `_article_store`. The `artifact_exists` method is being called with the parameters
           # `slug` and "plan", and the result is being negated with the `not` keyword.
            if not self._article_store.artifact_exists(slug, "plan", round=round_num):
                return OrchestratorDecision(
                    action="agent",
                    next_agent="planner",
                    next_stage=ArticleStage.PLAN_READY,
                    reason=(
                        f"Round {round_num} replan has diagnostics but no "
                        f"{artifact_file_name('plan', round_num)}; run planner first."
                    ),
                )

        validation = self._article_store.read_plan_validation_for_article_round(slug, round_num)

        if validation is None:
            self._agent_runtime.emit_event(
                "workflow.plan_validation.started",
                workflow_run.latest_run_id or "",
                "",
                {
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "slug": slug,
                    "round": round_num,
                    "plan_validation_round": workflow_run.plan_validation_round,
                },
            )
            return OrchestratorDecision(
                action="agent",
                next_agent="contract_validator",
                next_stage=ArticleStage.PLAN_READY,
                reason="Contract exists but no plan validation; run contract_validator.",
            )

        verdict = validation.get("verdict", "").upper()

        if verdict == "PASS":
            if self._replan_engine.requires_carryover_mapping(workflow_run):
                expected_ids = self._replan_engine.collect_previous_failed_item_ids(workflow_run)
                ok, missing_ids = self._replan_engine.validate_carryover_mapping(
                    slug=slug,
                    round_num=round_num,
                    expected_failed_ids=expected_ids,
                )
                if not ok:
                    attempts = self._replan_engine.count_round_planner_runs(workflow_run)
                    max_attempts = max(1, int(os.getenv("AFPY_REPLAN_CARRYOVER_MAX_ATTEMPTS", "2")))
                    self._agent_runtime.emit_event(
                        "workflow.plan.carryover_mapping_missing",
                        workflow_run.latest_run_id or "",
                        "",
                        {
                            "workflow_run_id": workflow_run.workflow_run_id,
                            "slug": slug,
                            "round": round_num,
                            "planner_attempts_this_round": attempts,
                            "max_attempts": max_attempts,
                            "expected_failed_item_ids": expected_ids,
                            "missing_failed_item_ids": missing_ids,
                        },
                    )
                    if attempts >= max_attempts:
                        return OrchestratorDecision(
                            action="checkpoint",
                            checkpoint_reason=CheckpointReason.PLAN_CARRYOVER_MAPPING_MISSING.value,
                            checkpoint_prompt=(
                                "Round replan must absorb previous failed_items, but plan is missing "
                                "a keep/fix mapping section. Please ask planner to keep good parts and "
                                "map every failed item to a concrete fix task with acceptance criteria."
                            ),
                        )
                    return OrchestratorDecision(
                        action="agent",
                        next_agent="planner",
                        next_stage=ArticleStage.PLAN_READY,
                        reason="Carryover mapping missing; replan in same round.",
                    )
            self._agent_runtime.emit_event(
                "workflow.plan_validation.passed",
                workflow_run.latest_run_id or "",
                "",
                {
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "slug": slug,
                    "round": round_num,
                    "plan_validation_round": workflow_run.plan_validation_round,
                },
            )
            if workflow_run.plan_approved:
                return OrchestratorDecision(
                    action="agent",
                    next_agent="writer",
                    next_stage=ArticleStage.DRAFT_READY,
                )
            self._agent_runtime.emit_event(
                "workflow.plan.approval_required",
                workflow_run.latest_run_id or "",
                "",
                {
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "slug": slug,
                    "round": round_num,
                },
            )
            return OrchestratorDecision(
                action="checkpoint",
                checkpoint_reason=CheckpointReason.PLAN_APPROVAL_REQUIRED.value,
                checkpoint_prompt=(
                    f"Plan and contract for round {round_num} have passed validation. "
                    "Please review and approve the plan before the writer begins."
                ),
            )

        failed_items = validation.get("failed_items", [])
        self._agent_runtime.emit_event(
            "workflow.plan_validation.failed",
            workflow_run.latest_run_id or "",
            "",
            {
                "workflow_run_id": workflow_run.workflow_run_id,
                "slug": slug,
                "round": round_num,
                "plan_validation_round": workflow_run.plan_validation_round,
                "failed_items": [i.get("id") for i in failed_items if i.get("id")],
            },
        )
        if self._replan_engine.plan_validation_requires_contract_revision(failed_items):
            return OrchestratorDecision(
                action="checkpoint",
                checkpoint_reason=CheckpointReason.CONTRACT_REVISION_REQUIRED.value,
                checkpoint_prompt=(
                    "Plan validation failed because the contract or source/intent baseline may be wrong. "
                    "Review the failed items, then approve contract revision only if the acceptance baseline "
                    "should change. If this is only a plan implementation issue, reject this checkpoint and "
                    "fix the plan against the existing contract."
                ),
            )
        if workflow_run.plan_validation_round < workflow_run.max_plan_validation_rounds:
            return OrchestratorDecision(
                action="agent",
                next_agent="planner",
                next_stage=ArticleStage.PLAN_READY,
                reason=f"Plan validation failed (round {workflow_run.plan_validation_round}); replan.",
            )

        return OrchestratorDecision(
            action="checkpoint",
            checkpoint_reason=CheckpointReason.PLAN_VALIDATION_RETRY_REQUIRED.value,
            checkpoint_prompt=(
                f"Plan validation failed after {workflow_run.plan_validation_round} validation attempts, "
                "but the failed items target the plan and can be repaired without changing the contract. "
                "Continue to ask planner to revise the current plan against plan-validation failed_items, "
                "or reject to stop the workflow."
            ),
        )

    def _decide_after_review(self, workflow_run: ArticleWorkflowRun) -> OrchestratorDecision:
        from app.workflows.article.artifact_paths import artifact_relative_path

        if not self._article_store.artifact_exists(
            workflow_run.slug, "review", round=workflow_run.round
        ):
            return OrchestratorDecision(
                action="block",
                reason=(
                    "Review artifact is missing. Required path: "
                    f"{artifact_relative_path(workflow_run.slug, 'review', workflow_run.round)}."
                ),
            )

        structured = self._article_store.read_structured_review_result(
            workflow_run.slug, workflow_run.round
        )

        if structured is not None:
            self._agent_runtime.emit_event(
                "workflow.review.structured_parsed",
                workflow_run.latest_run_id or "",
                "",
                {
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "slug": workflow_run.slug,
                    "round": workflow_run.round,
                    "verdict": structured.get("verdict"),
                    "score": structured.get("score"),
                },
            )
            verdict = structured.get("verdict", "").upper()
            failed_items = structured.get("failed_items", [])
            score = structured.get("score")

            if score is not None and score < ROUND_POLICY["pass_threshold"]:
                verdict = "FAIL"

            if verdict == "PASS" and not any(
                item.get("severity") == "high" for item in failed_items
            ):
                return OrchestratorDecision(
                    action="agent",
                    next_agent="fact_checker",
                    next_stage=ArticleStage.FACT_CHECK_READY,
                )

            if verdict == "FAIL" or failed_items:
                failure_ids = [item.get("id") for item in failed_items if item.get("id")]
                self._agent_runtime.emit_event(
                    "workflow.review.failed_items_detected",
                    workflow_run.latest_run_id or "",
                    "",
                    {
                        "workflow_run_id": workflow_run.workflow_run_id,
                        "slug": workflow_run.slug,
                        "round": workflow_run.round,
                        "failure_item_ids": failure_ids,
                    },
                )
                if workflow_run.round < MAX_ROUNDS_DEFAULT:
                    return OrchestratorDecision(
                        action="checkpoint",
                        checkpoint_reason=CheckpointReason.REVIEW_FAILED.value,
                        checkpoint_prompt=(
                            "Review failed. Please decide whether to continue to the next round rewrite."
                        ),
                        next_stage=ArticleStage.PLAN_READY,
                        reason=f"Review failed with {len(failed_items)} structured failed items.",
                    )
                return OrchestratorDecision(
                    action="block",
                    reason=f"Review failed and max rounds ({MAX_ROUNDS_DEFAULT}) reached.",
                )

        verdict = self._article_store.read_review_verdict(
            workflow_run.slug, workflow_run.round
        )
        if verdict is None:
            return OrchestratorDecision(
                action="fail",
                reason="Could not parse review verdict.",
            )

        if verdict == "PASS":
            return OrchestratorDecision(
                action="agent",
                next_agent="fact_checker",
                next_stage=ArticleStage.FACT_CHECK_READY,
            )

        if verdict == "FAIL":
            if workflow_run.round < MAX_ROUNDS_DEFAULT:
                return OrchestratorDecision(
                    action="checkpoint",
                    checkpoint_reason=CheckpointReason.REVIEW_FAILED.value,
                    checkpoint_prompt=(
                        "Review failed. Please decide whether to continue to the next round rewrite."
                    ),
                    next_stage=ArticleStage.PLAN_READY,
                )
            return OrchestratorDecision(
                action="block",
                reason=f"Review failed and max rounds ({MAX_ROUNDS_DEFAULT}) reached.",
            )

        return OrchestratorDecision(
            action="fail",
            reason=f"Unexpected review verdict: {verdict}",
        )

    def _decide_after_research(self, workflow_run: ArticleWorkflowRun) -> OrchestratorDecision:
        from app.workflows.article.artifact_paths import artifact_relative_path

        min_sources = max(1, int(os.getenv("AFPY_RESEARCH_MIN_SOURCES", "2")))
        source_count = self._article_store.read_research_source_count(workflow_run.slug)
        if source_count is None:
            return OrchestratorDecision(
                action="fail",
                reason=(
                    f"Research artifact missing: {artifact_relative_path(workflow_run.slug, 'research')}"
                ),
            )
        if source_count < min_sources or self._article_store.research_declares_insufficient(workflow_run.slug):
            return OrchestratorDecision(
                action="checkpoint",
                checkpoint_reason=CheckpointReason.RESEARCH_SOURCES_INSUFFICIENT.value,
                checkpoint_prompt=(
                    f"Research sources are insufficient ({source_count}/{min_sources}). "
                    "Please fix web_search/backend configuration and rerun research."
                ),
            )
        return OrchestratorDecision(
            action="agent",
            next_agent="planner",
            next_stage=ArticleStage.BRIEF_READY,
        )

    def _decide_after_fact_check(self, workflow_run: ArticleWorkflowRun) -> OrchestratorDecision:
        from app.workflows.article.artifact_paths import artifact_relative_path

        if not self._article_store.artifact_exists(
            workflow_run.slug, "fact_check", round=workflow_run.round
        ):
            return OrchestratorDecision(
                action="block",
                checkpoint_reason=CheckpointReason.REQUIRED_ARTIFACT_MISSING.value,
                reason=(
                    "Fact-check artifact is missing. Required path: "
                    f"{artifact_relative_path(workflow_run.slug, 'fact_check', workflow_run.round)}."
                ),
            )

        structured = self._article_store.read_structured_fact_check_result(
            workflow_run.slug, workflow_run.round
        )

        if structured is not None:
            self._agent_runtime.emit_event(
                "workflow.fact.structured_parsed",
                workflow_run.latest_run_id or "",
                "",
                {
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "slug": workflow_run.slug,
                    "round": workflow_run.round,
                    "risk_level": structured.get("risk_level"),
                    "required_rewrite": structured.get("required_rewrite"),
                },
            )
            risk_level = structured.get("risk_level", "").lower()
            required_rewrite = bool(structured.get("required_rewrite", False))
            failed_items = structured.get("failed_items", [])

            if required_rewrite or failed_items:
                failure_ids = [item.get("id") for item in failed_items if item.get("id")]
                self._agent_runtime.emit_event(
                    "workflow.fact.failed_items_detected",
                    workflow_run.latest_run_id or "",
                    "",
                    {
                        "workflow_run_id": workflow_run.workflow_run_id,
                        "slug": workflow_run.slug,
                        "round": workflow_run.round,
                        "failure_item_ids": failure_ids,
                    },
                )
                if workflow_run.round < MAX_ROUNDS_DEFAULT:
                    return OrchestratorDecision(
                        action="agent",
                        next_agent="planner",
                        next_stage=ArticleStage.PLAN_READY,
                        reason=f"Fact-check reports {risk_level} risk with failed items.",
                    )
                return OrchestratorDecision(
                    action="block",
                    reason=f"Fact-check reports {risk_level} risk and max rounds ({MAX_ROUNDS_DEFAULT}) reached.",
                )

            if risk_level == "low":
                return OrchestratorDecision(
                    action="agent",
                    next_agent="finalizer",
                    next_stage=ArticleStage.FINAL_READY,
                )

        risk = self._article_store.read_fact_check_risk(
            workflow_run.slug, workflow_run.round
        )
        if risk is None:
            return OrchestratorDecision(
                action="fail",
                reason="Could not parse fact-check risk.",
            )

        if risk == "low":
            return OrchestratorDecision(
                action="agent",
                next_agent="finalizer",
                next_stage=ArticleStage.FINAL_READY,
            )

        if risk in ("medium", "high"):
            if workflow_run.round < MAX_ROUNDS_DEFAULT:
                return OrchestratorDecision(
                    action="agent",
                    next_agent="planner",
                    next_stage=ArticleStage.PLAN_READY,
                )
            return OrchestratorDecision(
                action="block",
                reason=f"Fact-check reports {risk} risk and max rounds ({MAX_ROUNDS_DEFAULT}) reached.",
            )

        return OrchestratorDecision(
            action="fail",
            reason=f"Unexpected fact-check risk: {risk}",
        )

    def _decide_after_final_ready(self, workflow_run: ArticleWorkflowRun) -> OrchestratorDecision:
        from app.workflows.article.artifact_paths import artifact_relative_path

        if not self._article_store.artifact_exists(workflow_run.slug, "final"):
            return OrchestratorDecision(
                action="fail",
                reason=(
                    f"Final artifact missing: "
                    f"{artifact_relative_path(workflow_run.slug, 'final')}"
                ),
            )
        return OrchestratorDecision(action="complete")
