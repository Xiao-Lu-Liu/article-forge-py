"""Agent runtime and checkpoint helpers for the article orchestrator.

Encapsulates session lifecycle, agent-spec construction, checkpoint
management, and artifact output persistence.  Keeps runtime glue separate
from workflow decision logic.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable

from app.runtime.event_store import EventStore
from app.runtime.models import AgentSpec, Event, RunStatus, Session
from app.runtime.session_manager import SessionManager
from app.storage.article_store import ArticleStore
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.checkpoint_policy import (
    CheckpointReason,
    apply_checkpoint_resolution,
    default_resolution,
    should_auto_resolve,
)
from app.workflows.article.intent_clarification import (
    extract_intent_clarification_prompt,
    extract_intent_protocol_metadata,
    has_intent_structured_block,
)
from app.workflows.article.models import (
    ArticleStage,
    ArticleWorkflowRun,
    ArtifactMetadata,
    RunHistoryEntry,
    WorkflowStatus,
)
from app.workflows.article.intent_clarification import extract_intent_clarification_prompt

if TYPE_CHECKING:
    from app.workflows.article.model_routing import ModelRoutingService
    from app.workflows.article.skills.service import SkillService


INTENT_CLARIFICATION_PROTOCOL = """Intent clarification output protocol:
- If the article intent is clear enough to continue, include:
  intent_status: ready
  can_proceed: true
- If you need user clarification, do not proceed to research. Include:
  intent_status: needs_clarification
  can_proceed: false
  questions:
  - <question 1>
  - <question 2>
  - <question 3>
- Ask at most 3 high-signal questions. Do not hide clarification needs only in prose."""


class AgentRuntime:
    """Runtime glue between the orchestrator and the underlying execution layer.

    Responsibilities:
    - Create and track agent sessions.
    - Build AgentSpec with prompts, tools, and model routing.
    - Manage checkpoints (create, auto-resolve, handle resolution).
    - Persist agent outputs and update artifact indexes.
    - Emit workflow events.

    Not responsible for:
    - Deciding which agent runs next (orchestrator).
    - Prompt text engineering (PromptBuilder).
    - Fix-contract generation (ReplanEngine).
    """

    def __init__(
        self,
        session_manager: SessionManager,
        checkpoint_service: CheckpointService,
        article_store: ArticleStore,
        event_store: EventStore | None = None,
        skill_service: "SkillService | None" = None,
        model_routing_service: "ModelRoutingService | None" = None,
    ) -> None:
        self._session_manager = session_manager
        self._checkpoint_service = checkpoint_service
        self._article_store = article_store
        self._event_store = event_store
        self._skill_service = skill_service
        self._model_routing_service = model_routing_service

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def create_agent_session(
        self, workflow_run: ArticleWorkflowRun, agent_name: str
    ) -> Session:
        session = self._session_manager.create_session(
            agent_name=agent_name,
            workflow_run_id=workflow_run.workflow_run_id,
        )
        workflow_run.session_index[agent_name] = session.session_id
        return session

    # ------------------------------------------------------------------
    # Agent spec construction
    # ------------------------------------------------------------------

    def build_agent_spec(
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
        from app.storage.prompt_store import get_agent_prompt, inject_article_context
        from app.workflows.article.artifact_paths import artifact_relative_path
        from app.workflows.article.spec import ACTORS

        raw_prompt = get_agent_prompt(agent_name)

        if raw_prompt is None:
            fallbacks: dict[str, str] = {
                "intent_clarifier": "You are an Intent Clarifier. Clarify the article goal and output intent.md.",
                "researcher": "You are a Researcher. Research source material and output research.md.",
                "planner": "You are a Planner. Create brief.md, plan-vN.md, and contract-vN.json for initial plans. For replans, update plan-vN.md from the system-generated fix-contract-vN.json.",
                "contract_validator": "You are a Contract Validator. Validate plan and contract against intent and research, output plan-validation-vN.md with structured verdict.",
                "writer": "You are a Writer. Write the draft based on brief, plan, and contract.",
                "reviewer": "You are a Reviewer. Review the draft against the contract and output a structured verdict with failed items.",
                "fact_checker": "You are a Fact Checker. Check facts against contract and research, output structured risk assessment with failed items.",
                "finalizer": "You are a Finalizer. Produce the final article from the approved draft.",
            }
            prompt_template = fallbacks.get(agent_name, f"You are the {agent_name} agent.")
        else:
            prompt_template = inject_article_context(
                raw_prompt,
                slug=slug,
                raw_idea=raw_idea,
                target_reader=target_reader,
                article_type=article_type,
                source_materials=source_materials,
                constraints=constraints,
                round=round,
            )

        if agent_name == "intent_clarifier":
            prompt_template = f"{prompt_template}\n\n{INTENT_CLARIFICATION_PROTOCOL}"

        if workflow_run is not None and self._skill_service is not None:
            current_stage = workflow_run.stage.value
            prompt_template, resolution = self._skill_service.get_prompt_for_stage(
                workflow_run_id=workflow_run.workflow_run_id,
                stage=current_stage,
                base_prompt=prompt_template,
            )
            if not resolution.resolved and resolution.fallback_reason:
                self.emit_event(
                    "workflow.skill.fallback",
                    workflow_run.latest_run_id or "",
                    "",
                    {
                        "workflow_run_id": workflow_run.workflow_run_id,
                        "stage": current_stage,
                        "reason": resolution.fallback_reason,
                    },
                )

        if agent_name in ("planner", "writer", "reviewer", "fact_checker") and workflow_run is not None:
            contract = self._read_effective_contract(slug, workflow_run.round)
            if contract:
                contract_block = (
                    "\n\n---\nCurrent Contract (round {round}):\n```json\n"
                    f"{__import__('json').dumps(contract, indent=2, ensure_ascii=False)}"
                    "\n```\n---"
                )
                prompt_template = f"{prompt_template}{contract_block}"
            fix_contract = self._article_store.read_fix_contract(slug, workflow_run.round)
            if fix_contract:
                fix_contract_block = (
                    f"\n\n---\nFix Contract (round {workflow_run.round}, derived only from previous round diagnostics):\n```json\n"
                    f"{__import__('json').dumps(fix_contract, indent=2, ensure_ascii=False)}"
                    "\n```\n---"
                )
                prompt_template = f"{prompt_template}{fix_contract_block}"

        current_round = round or 1
        artifact_path_guide = (
            "\n\nArtifact path guide (must use these paths with fs_read/fs_write):\n"
            f"- intent: {artifact_relative_path(slug, 'intent')}\n"
            f"- series_context: {artifact_relative_path(slug, 'series_context')} (system-generated; read-only for agents)\n"
            f"- research: {artifact_relative_path(slug, 'research')}\n"
            f"- brief: {artifact_relative_path(slug, 'brief')}\n"
            f"- plan: {artifact_relative_path(slug, 'plan', current_round)}\n"
            f"- contract: {artifact_relative_path(slug, 'contract', current_round)}\n"
            f"- fix_contract: {artifact_relative_path(slug, 'fix_contract', current_round)}\n"
            f"- plan_validation: {artifact_relative_path(slug, 'plan_validation', current_round)}\n"
            f"- draft: {artifact_relative_path(slug, 'draft', current_round)}\n"
            f"- review: {artifact_relative_path(slug, 'review', current_round)}\n"
            f"- fact_check: {artifact_relative_path(slug, 'fact_check', current_round)}\n"
            f"- final: {artifact_relative_path(slug, 'final')}\n"
            "Use only the canonical artifact paths above.\n"
        )

        if agent_name == "researcher":
            artifact_path_guide += (
                "\nSource priority rules for Researcher:\n"
                "- Search and rank sources in this order: (1) peer-reviewed papers, "
                "official standards, and technical whitepapers; (2) high-quality "
                "open-source projects with evidence such as stars, recent commits, "
                "releases, issues, benchmarks, or production cases; (3) major-lab "
                "or major-company docs and engineering posts such as Anthropic, "
                "OpenAI, Google, Meta, Microsoft, and AWS; (4) other blogs, media, "
                "and secondary summaries.\n"
                "- Do not treat GitHub stars alone as factual proof. Stars indicate "
                "adoption/attention, not correctness; pair GitHub sources with docs, "
                "benchmarks, releases, or implementation evidence.\n"
                "- In research.md, assign stable source ids (S1, S2, ...) and include "
                "for each source: tier, title/project, URL, date/version when known, "
                "and supported_claims.\n"
                "- Create an Evidence Map section mapping precise numbers, "
                "percentages, thresholds, benchmarks, version-sensitive claims, and "
                "named product capabilities to source ids.\n"
                "- If a precise claim has no source id, mark it as unsupported and "
                "recommend qualitative wording instead of a precise value.\n"
            )
        elif agent_name == "writer":
            artifact_path_guide += (
                "\nSource annotation rules for Writer:\n"
                "- Any precise number, percentage, threshold, benchmark, date-sensitive "
                "version claim, or named product capability must be traceable to "
                "research.md, contract-vN.json, or explicit source material.\n"
                "- Mark sourced claims inline with a compact source label, for example "
                "`[Source: research.md#S2]`, `[Source: contract-vN:C4]`, or "
                "`[Source: user-provided]`.\n"
                "- If a precise value has no source, either remove the precise value "
                "or rewrite it as a qualitative statement before writing draft-vN.md.\n"
                "- Do not rely on softening words such as 'usually', 'often', or "
                "'in practice' as a substitute for source attribution.\n"
            )
        elif agent_name == "reviewer":
            artifact_path_guide += (
                "\nWhen you are reviewer, you MUST include a fenced JSON block "
                "with the following structure:\n"
                '```json\n{\n  "review_version": "review_result_v1",\n'
                '  "contract_id": "contract-vN.json",\n'
                '  "verdict": "PASS" or "FAIL",\n'
                '  "score": 0-100,\n'
                '  "suggested_rewrite": true/false,\n'
                '  "rewrite_scope_recommendation": "micro/section/full",\n'
                '  "keep_items": ["..."],\n'
                '  "failed_items": [\n    {\n      "id": "R1",\n'
                '      "contract_item_id": "C1",\n'
                '      "severity": "high/medium/low",\n'
                '      "reason": "...",\n'
                '      "rewrite_instruction": "..."\n    }\n  ]\n}\n```\n'
                "Also include a prose summary above the JSON block.\n"
                "Reviewer must fail any precise number, percentage, threshold, "
                "benchmark, date-sensitive version claim, or named product capability "
                "that lacks an inline source label. The rewrite_instruction must say "
                "the unsupported precise value must be removed by default and rewritten "
                "qualitatively. Only keep the precise value if the writer can add a "
                "concrete, traceable source label. Softening words alone are not "
                "sufficient.\n"
            )
        elif agent_name == "fact_checker":
            artifact_path_guide += (
                "\nWhen you are fact_checker, you MUST include a fenced JSON block "
                "with the following structure:\n"
                '```json\n{\n  "fact_check_version": "fact_check_result_v1",\n'
                '  "contract_id": "contract-vN.json",\n'
                '  "risk_level": "low/medium/high",\n'
                '  "required_rewrite": true/false,\n'
                '  "rewrite_scope_recommendation": "micro/section/full",\n'
                '  "keep_items": ["..."],\n'
                '  "checked_claims": [...],\n'
                '  "failed_items": [\n    {\n      "id": "F1",\n'
                '      "claim": "...",\n'
                '      "risk": "high/medium/low",\n'
                '      "reason": "...",\n'
                '      "rewrite_instruction": "..."\n    }\n  ]\n}\n```\n'
                "Also include a prose summary above the JSON block.\n"
                "If a precise number, percentage, threshold, or date-sensitive claim "
                "has no verifiable source, include it in failed_items even when the "
                "overall risk_level is low. Its rewrite_instruction must require "
                "removing the precise value or adding a concrete source; adding only "
                "softening words is not sufficient.\n"
            )
        elif agent_name == "contract_validator":
            artifact_path_guide += (
                "\nWhen you are contract_validator, you MUST include a fenced JSON block "
                "with the following structure:\n"
                '```json\n{\n  "plan_validation_version": "plan_validation_result_v1",\n'
                '  "contract_id": "contract-vN.json",\n'
                '  "verdict": "PASS" or "FAIL",\n'
                '  "failed_items": [\n    {\n      "id": "PV1",\n'
                '      "target": "plan/contract/plan_contract_alignment/source_or_intent",\n'
                '      "severity": "high/medium/low",\n'
                '      "reason": "...",\n'
                '      "replan_instruction": "..."\n    }\n  ]\n}\n```\n'
                "Also include a prose summary above the JSON block.\n"
            )
        else:
            artifact_path_guide += (
                "\nWhen you are reviewer, include a strict first line exactly as:\n"
                "- VERDICT: PASS\n"
                "or\n"
                "- VERDICT: FAIL\n"
            )

        prompt_template = f"{prompt_template}{artifact_path_guide}"

        actor = ACTORS.get(agent_name)
        allowed_tools = actor.allowed_tools if actor else ["fs_write"]

        model: str | None = None
        if workflow_run is not None and self._model_routing_service is not None:
            try:
                model_config, fallback_reason = self._model_routing_service.resolve(
                    workflow_run.workflow_run_id, agent_name
                )
                model = model_config.model
                self.emit_event(
                    "workflow.model.selected",
                    workflow_run.latest_run_id or "",
                    "",
                    {
                        "workflow_run_id": workflow_run.workflow_run_id,
                        "agent": agent_name,
                        "role": self._model_routing_service._agent_to_role(agent_name),
                        "provider": model_config.provider,
                        "model": model_config.model,
                        "fallback_reason": fallback_reason or None,
                    },
                )
            except ValueError as exc:
                self.emit_event(
                    "workflow.model.fallback",
                    workflow_run.latest_run_id or "",
                    "",
                    {
                        "workflow_run_id": workflow_run.workflow_run_id,
                        "agent": agent_name,
                        "reason": str(exc),
                    },
                )

        return AgentSpec(
            name=agent_name,
            prompt_template=prompt_template,
            allowed_tools=allowed_tools,
            model=model,
        )

    # ------------------------------------------------------------------
    # Event emission
    # ------------------------------------------------------------------

    def emit_event(
        self,
        event_type: str,
        run_id: str,
        session_id: str,
        payload: dict[str, object],
    ) -> None:
        if self._event_store is None:
            return
        self._event_store.append(
            Event(
                event_type=event_type,
                timestamp=datetime.now(timezone.utc),
                run_id=run_id,
                session_id=session_id,
                payload=payload,
            )
        )

    def emit_progress(self, workflow_run: ArticleWorkflowRun) -> None:
        pass  # Callback is handled by the orchestrator itself.

    # ------------------------------------------------------------------
    # Checkpoint helpers
    # ------------------------------------------------------------------

    def create_checkpoint_step(
        self,
        workflow_run: ArticleWorkflowRun,
        decision,  # OrchestratorDecision
    ) -> ArticleWorkflowRun:
        reason = decision.checkpoint_reason or "workflow_checkpoint"
        checkpoint = self._checkpoint_service.create_checkpoint(
            workflow_run_id=workflow_run.workflow_run_id,
            stage=workflow_run.stage,
            round=workflow_run.round,
            reason=reason,
            prompt=decision.checkpoint_prompt or "Please make a decision.",
        )
        previous_auto_resolutions = self.count_auto_resolved_checkpoints(
            workflow_run, reason
        )
        if should_auto_resolve(reason, previous_auto_resolutions):
            resolution = default_resolution(reason)
            self._checkpoint_service.resolve_checkpoint(
                checkpoint.checkpoint_id,
                resolution,
                "auto-resolved by checkpoint policy",
            )
            workflow_run.status = WorkflowStatus.RUNNING
            workflow_run.active_checkpoint_id = None
            workflow_run = apply_checkpoint_resolution(
                workflow_run,
                reason=reason,
                resolution=resolution,
            )
            self.emit_event(
                "workflow.checkpoint.auto_resolved",
                workflow_run.latest_run_id or "",
                "",
                {
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "slug": workflow_run.slug,
                    "round": workflow_run.round,
                    "reason": reason,
                    "resolution": resolution,
                    "previous_auto_resolutions": previous_auto_resolutions,
                },
            )
            workflow_run.updated_at = datetime.now(timezone.utc)
            return workflow_run

        workflow_run.active_checkpoint_id = checkpoint.checkpoint_id
        workflow_run.status = WorkflowStatus.WAITING_CHECKPOINT
        workflow_run.updated_at = datetime.now(timezone.utc)
        return workflow_run

    def count_auto_resolved_checkpoints(
        self, workflow_run: ArticleWorkflowRun, reason: str
    ) -> int:
        return sum(
            1
            for checkpoint in self._checkpoint_service.list_for_workflow(
                workflow_run.workflow_run_id
            )
            if checkpoint.reason == reason
            and checkpoint.stage == workflow_run.stage
            and checkpoint.round == workflow_run.round
            and (checkpoint.resolution or "").startswith("continue: auto-resolved")
        )

    def handle_checkpoint_resolution(
        self, workflow_run: ArticleWorkflowRun
    ) -> ArticleWorkflowRun:
        checkpoint_id = workflow_run.active_checkpoint_id
        if not checkpoint_id:
            return self.mark_blocked_or_failed(
                workflow_run,
                reason="WAITING_CHECKPOINT but no active_checkpoint_id.",
            )

        checkpoint = self._checkpoint_service.load_checkpoint(checkpoint_id)
        if checkpoint is None:
            return self.mark_blocked_or_failed(
                workflow_run,
                reason=f"Checkpoint {checkpoint_id} not found.",
            )

        if checkpoint.status.value == "pending":
            return workflow_run

        if checkpoint.status.value == "rejected":
            return self.mark_blocked_or_failed(
                workflow_run,
                reason=f"Checkpoint rejected: {checkpoint.resolution}",
                action="block",
            )

        if checkpoint.status.value == "resolved":
            workflow_run.status = WorkflowStatus.RUNNING
            workflow_run.active_checkpoint_id = None
            resolution = (checkpoint.resolution or "continue").split(":", 1)[0].strip()

            if checkpoint.reason == CheckpointReason.PLAN_APPROVAL_REQUIRED.value:
                workflow_run = apply_checkpoint_resolution(
                    workflow_run,
                    reason=checkpoint.reason,
                    resolution="continue",
                )
                self.emit_event(
                    "workflow.plan.approved",
                    workflow_run.latest_run_id or "",
                    "",
                    {
                        "workflow_run_id": workflow_run.workflow_run_id,
                        "slug": workflow_run.slug,
                        "round": workflow_run.round,
                    },
                )
                workflow_run.updated_at = datetime.now(timezone.utc)
                return workflow_run

            if checkpoint.reason == CheckpointReason.CONTRACT_REVISION_REQUIRED.value:
                workflow_run = apply_checkpoint_resolution(
                    workflow_run,
                    reason=checkpoint.reason,
                    resolution="continue",
                )
                self.emit_event(
                    "workflow.contract.revision_approved",
                    workflow_run.latest_run_id or "",
                    "",
                    {
                        "workflow_run_id": workflow_run.workflow_run_id,
                        "slug": workflow_run.slug,
                        "round": workflow_run.round,
                    },
                )
                workflow_run.updated_at = datetime.now(timezone.utc)
                return workflow_run

            if checkpoint.reason == CheckpointReason.PLAN_VALIDATION_RETRY_REQUIRED.value:
                workflow_run = apply_checkpoint_resolution(
                    workflow_run,
                    reason=checkpoint.reason,
                    resolution="continue",
                )
                self.emit_event(
                    "workflow.plan_validation.retry_approved",
                    workflow_run.latest_run_id or "",
                    "",
                    {
                        "workflow_run_id": workflow_run.workflow_run_id,
                        "slug": workflow_run.slug,
                        "round": workflow_run.round,
                        "plan_validation_round": workflow_run.plan_validation_round,
                        "max_plan_validation_rounds": workflow_run.max_plan_validation_rounds,
                    },
                )
                workflow_run.updated_at = datetime.now(timezone.utc)
                return workflow_run

            workflow_run = apply_checkpoint_resolution(
                workflow_run,
                reason=checkpoint.reason,
                resolution="rewrite" if resolution == "rewrite" else "continue",
            )
            workflow_run.updated_at = datetime.now(timezone.utc)
            return workflow_run

        return workflow_run

    # ------------------------------------------------------------------
    # Terminal state helpers
    # ------------------------------------------------------------------

    def mark_completed(self, workflow_run: ArticleWorkflowRun) -> ArticleWorkflowRun:
        workflow_run.status = WorkflowStatus.COMPLETED
        workflow_run.current_agent = None
        workflow_run.updated_at = datetime.now(timezone.utc)
        return workflow_run

    def mark_blocked_or_failed(
        self,
        workflow_run: ArticleWorkflowRun,
        *,
        reason: str,
        action: str = "fail",
    ) -> ArticleWorkflowRun:
        if action == "block":
            workflow_run.status = WorkflowStatus.BLOCKED
        else:
            workflow_run.status = WorkflowStatus.FAILED
        workflow_run.current_agent = None
        workflow_run.last_blocked_reason = reason
        if reason:
            workflow_run.run_history.append(
                RunHistoryEntry(
                    stage=workflow_run.stage,
                    round=workflow_run.round,
                    agent="orchestrator",
                    run_id="",
                    session_id="",
                    produced_artifacts=[],
                )
            )
        workflow_run.updated_at = datetime.now(timezone.utc)
        return workflow_run

    # ------------------------------------------------------------------
    # Artifact persistence helpers
    # ------------------------------------------------------------------

    def persist_completed_agent_output_if_missing(
        self,
        workflow_run: ArticleWorkflowRun,
        agent_name: str,
        assistant_output: str,
    ) -> None:
        if agent_name != "intent_clarifier":
            self._persist_recoverable_output_if_missing(
                workflow_run, agent_name, assistant_output
            )
            return

        content = assistant_output.strip()
        if not content:
            return
        has_protocol_content = bool(
            extract_intent_protocol_metadata(content)
            or extract_intent_clarification_prompt(content)
            or has_intent_structured_block(content)
            or "intent_status" in content.lower()
            or "can_proceed" in content.lower()
        )
        if self._article_store.artifact_exists(workflow_run.slug, "intent") and not has_protocol_content:
            return
        self._article_store.write_artifact(
            workflow_run.slug,
            "intent",
            content,
            metadata={
                "produced_by": agent_name,
                "run_id": workflow_run.latest_run_id or "",
                "fallback_reason": "agent_completed_without_fs_write",
            },
        )
        self.emit_event(
            "workflow.artifact.persisted_from_output",
            workflow_run.latest_run_id or "",
            "",
            {
                "workflow_run_id": workflow_run.workflow_run_id,
                "slug": workflow_run.slug,
                "agent": agent_name,
                "artifact_type": "intent",
                "reason": "agent_completed_without_fs_write",
            },
        )

    def _persist_recoverable_output_if_missing(
        self,
        workflow_run: ArticleWorkflowRun,
        agent_name: str,
        assistant_output: str,
    ) -> None:
        artifact_type = self.required_output_artifact_type(agent_name)
        if artifact_type not in {"review", "fact_check", "final"}:
            return

        content = assistant_output.strip()
        if not content:
            return

        round_num = self.required_output_round(workflow_run, artifact_type)
        if self._article_store.artifact_exists(
            workflow_run.slug, artifact_type, round=round_num
        ):
            return

        if not self._output_can_recover_artifact(artifact_type, content):
            return

        self._article_store.write_artifact(
            workflow_run.slug,
            artifact_type,
            content,
            round=round_num,
            metadata={
                "produced_by": agent_name,
                "run_id": workflow_run.latest_run_id or "",
                "fallback_reason": "agent_completed_without_fs_write",
            },
        )
        self.emit_event(
            "workflow.artifact.persisted_from_output",
            workflow_run.latest_run_id or "",
            "",
            {
                "workflow_run_id": workflow_run.workflow_run_id,
                "slug": workflow_run.slug,
                "agent": agent_name,
                "artifact_type": artifact_type,
                "round": round_num,
                "reason": "agent_completed_without_fs_write",
            },
        )

    @staticmethod
    def _output_can_recover_artifact(artifact_type: str, content: str) -> bool:
        lowered = content.lower()
        if artifact_type == "review":
            return (
                '"verdict"' in lowered
                or "'verdict'" in lowered
                or "review_version" in lowered
                or "verdict:" in lowered
                or "verdict：" in lowered
                or "整体判定" in content
            )
        if artifact_type == "fact_check":
            return (
                "fact_check_version" in lowered
                or '"risk_level"' in lowered
                or "'risk_level'" in lowered
                or "总体风险" in content
                or "overall risk" in lowered
                or re.search(r"(^|\n)\s*risk\s*[:：]\s*(low|medium|high)\b", lowered)
                is not None
            )
        if artifact_type == "final":
            return bool(re.search(r"^\s*#\s+\S+", content))
        return False

    @staticmethod
    def required_output_artifact_type(agent_name: str) -> str | None:
        return {
            "writer": "draft",
            "reviewer": "review",
            "fact_checker": "fact_check",
            "finalizer": "final",
        }.get(agent_name)

    @staticmethod
    def required_output_round(workflow_run: ArticleWorkflowRun, artifact_type: str) -> int | None:
        if artifact_type == "final":
            return None
        return workflow_run.round

    def update_artifact_index(
        self, workflow_run: ArticleWorkflowRun, agent_name: str
    ) -> None:
        artifacts = self._article_store.list_artifacts(workflow_run.slug)
        existing = {(a.artifact_type, a.round) for a in workflow_run.artifact_index}
        for artifact in artifacts:
            key = (artifact.artifact_type, artifact.round)
            if key not in existing:
                workflow_run.artifact_index.append(
                    ArtifactMetadata(
                        artifact_type=artifact.artifact_type,
                        file_name=artifact.file_name,
                        round=artifact.round,
                        produced_by=agent_name,
                        run_id=workflow_run.latest_run_id or "",
                    )
                )

    # ------------------------------------------------------------------
    # Intent helpers
    # ------------------------------------------------------------------

    def read_intent_content(
        self, workflow_run: ArticleWorkflowRun, assistant_output: str
    ) -> str:
        content = assistant_output
        try:
            if self._article_store.artifact_exists(workflow_run.slug, "intent"):
                content = self._article_store.read_artifact(workflow_run.slug, "intent")
        except FileNotFoundError:
            pass
        return content

    def extract_intent_clarification_prompt(
        self, workflow_run: ArticleWorkflowRun, assistant_output: str
    ) -> str | None:
        return extract_intent_clarification_prompt(
            self.read_intent_content(workflow_run, assistant_output)
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _read_effective_contract(self, slug: str, round_num: int) -> dict | None:
        json = __import__("json")
        for candidate_round in range(round_num, 0, -1):
            try:
                content = self._article_store.read_artifact(
                    slug, "contract", round=candidate_round
                )
                if content:
                    return json.loads(content)
            except (FileNotFoundError, json.JSONDecodeError):
                continue
        return None
