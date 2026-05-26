"""Workflow service: business operations for article workflows.

Provides a service layer interface for workflow CRUD and stepping operations.
This is the only entry point that CLI and UI should use for workflow operations.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from typing import Any, Literal
from uuid import uuid4

from app.runtime.event_store import EventStore
from app.runtime.models import Event
from app.runtime.paths import approvals_dir, events_dir, runs_dir, sessions_dir, workspace_dir
from app.storage.article_store import ArticleStore
from app.storage.workflow_store import WorkflowStore
from app.workflows.article.artifact_paths import article_dir as canonical_article_dir
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.checkpoint_policy import (
    allowed_resolutions,
    apply_checkpoint_resolution,
    default_resolution,
    should_auto_resolve,
)
from app.workflows.article.input import ArticleWorkflowInput
from app.workflows.article.models import (
    ArticleStage,
    ArticleWorkflowRun,
    WorkflowStatus,
)
from app.workflows.article.skills.config_store import SkillConfigStore
from app.workflows.article.skills.models import WorkflowSkillConfig
from app.workflows.article.skills.registry import SkillRegistry
from app.workflows.article.skills.service import SkillService


class WorkflowService:
    """Service layer for article workflow operations.

    Responsibilities:
    - Create, read, update, delete workflow runs
    - Step workflows through the orchestrator
    - Enforce business rules around workflow lifecycle

    Not responsible for:
    - Runtime execution (RunEngine handles that)
    - Direct store manipulation (WorkflowStore handles persistence)
    """

    def __init__(
        self,
        workflow_store: WorkflowStore,
        article_store: ArticleStore | None = None,
        checkpoint_service: CheckpointService | None = None,
        event_store: EventStore | None = None,
    ) -> None:
        self._store = workflow_store
        self._article_store = article_store or ArticleStore(
            workspace_dir(workflow_store._workflows_dir.parent)
        )
        self._checkpoint_service = checkpoint_service or CheckpointService(
            workflow_store._workflows_dir.parent
        )
        self._event_store = event_store or EventStore(events_dir(workflow_store._workflows_dir.parent))

    @staticmethod
    def validate_slug(slug: str) -> str:
        """Validate and normalize a workflow slug.

        Rules:
        - required after trimming
        - 3-64 characters
        """
        normalized = slug.strip()
        if not normalized:
            raise ValueError("Workflow slug cannot be empty.")
        if not 3 <= len(normalized) <= 64:
            raise ValueError("Workflow slug must be 3-64 characters long.")
        return normalized

    def create_workflow(
        self,
        input_data: ArticleWorkflowInput | str,
    ) -> ArticleWorkflowRun:
        """Create a new article workflow.

        Args:
            input_data: ArticleWorkflowInput containing article idea and metadata

        Returns:
            The newly created ArticleWorkflowRun

        Raises:
            ValueError: If a workflow with this slug already exists
            ValueError: If the input validation fails
        """
        # Backward-compatible slug-only creation for pre-M4 tests and CLI helpers.
        if isinstance(input_data, str):
            input_data = ArticleWorkflowInput(slug=input_data, raw_idea=input_data.strip())

        # Validate and normalize slug.
        normalized_slug = self.validate_slug(input_data.slug)
        input_data.slug = normalized_slug

        # Validate the input.
        input_data.validate()

        # Check if workflow already exists.
        if self._store.workflow_exists(normalized_slug):
            raise ValueError(f"Workflow already exists: {normalized_slug}")

        # Save the ArticleWorkflowInput first.
        self._store.save_workflow_input(input_data)

        # Create the workflow run.
        workflow_run = ArticleWorkflowRun(
            workflow_run_id=str(uuid4()),
            slug=normalized_slug,
            status=WorkflowStatus.RUNNING,
            stage=ArticleStage.IDEA_RECEIVED,
            round=1,
            input_ref=normalized_slug,
        )
        self._store.save_workflow_run(workflow_run)
        return workflow_run

    def get_workflow(self, slug: str) -> ArticleWorkflowRun | None:
        """Get a workflow by its slug.

        Args:
            slug: The workflow slug

        Returns:
            The workflow run if found, None otherwise
        """
        return self._store.load_by_slug(slug)

    def get_workflow_input(self, slug: str) -> ArticleWorkflowInput | None:
        """Get the article workflow input for a slug.

        Args:
            slug: The workflow slug

        Returns:
            The ArticleWorkflowInput if found, None otherwise
        """
        return self._store.load_workflow_input(slug)

    def list_workflows(self) -> list[ArticleWorkflowRun]:
        """List all workflow runs.

        Returns:
            List of all ArticleWorkflowRun objects, sorted by creation time
        """
        return self._store.list_workflow_runs()

    def step_workflow(
        self,
        slug: str,
        orchestrator_step_fn=None,
        user_input: str = "",
        article_input: ArticleWorkflowInput | None = None,
    ) -> ArticleWorkflowRun:
        """Advance a workflow by one step.

        Args:
            slug: The workflow slug
            orchestrator_step_fn: Optional function that takes workflow_run and
                user_input and returns updated workflow_run. If not provided,
                the workflow status is not changed but the workflow is returned.
            user_input: Optional user input to pass to the orchestrator
            article_input: Optional article workflow input for prompt injection

        Returns:
            The updated workflow run

        Raises:
            ValueError: If the workflow doesn't exist or cannot be stepped
        """
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            raise ValueError(f"Workflow not found: {slug}")

        if workflow_run.status in (
            WorkflowStatus.BLOCKED,
            WorkflowStatus.COMPLETED,
            WorkflowStatus.FAILED,
            WorkflowStatus.STEPPING,
        ):
            raise ValueError(f"Workflow cannot be stepped: status is {workflow_run.status.value}")

        if orchestrator_step_fn is not None:
            workflow_run = orchestrator_step_fn(workflow_run, user_input, article_input)
            workflow_run.updated_at = datetime.now(timezone.utc)
            self._store.save_workflow_run(workflow_run)

        return workflow_run

    def begin_workflow_step(self, slug: str) -> ArticleWorkflowRun:
        """Mark a workflow step as accepted for background execution."""
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            raise ValueError(f"Workflow not found: {slug}")

        if workflow_run.status == WorkflowStatus.WAITING_CHECKPOINT:
            workflow_run = self._auto_resolve_checkpoint_before_step(workflow_run)

        if workflow_run.status in (
            WorkflowStatus.BLOCKED,
            WorkflowStatus.COMPLETED,
            WorkflowStatus.FAILED,
            WorkflowStatus.STEPPING,
            WorkflowStatus.WAITING_HUMAN,
            WorkflowStatus.WAITING_CHECKPOINT,
        ):
            raise ValueError(f"Workflow cannot be stepped: status is {workflow_run.status.value}")

        workflow_run.status = WorkflowStatus.STEPPING
        workflow_run.last_blocked_reason = None
        workflow_run.updated_at = datetime.now(timezone.utc)
        self._store.save_workflow_run(workflow_run)
        return workflow_run

    def _auto_resolve_checkpoint_before_step(
        self,
        workflow_run: ArticleWorkflowRun,
    ) -> ArticleWorkflowRun:
        """Resolve policy-automated checkpoints before accepting a new step."""
        checkpoint_id = workflow_run.active_checkpoint_id
        if not checkpoint_id:
            return workflow_run
        checkpoint = self._checkpoint_service.load_checkpoint(checkpoint_id)
        if checkpoint is None:
            return workflow_run
        previous_auto_resolutions = sum(
            1
            for item in self._checkpoint_service.list_for_workflow(workflow_run.workflow_run_id)
            if item.reason == checkpoint.reason
            and item.stage == workflow_run.stage
            and item.round == workflow_run.round
            and (item.resolution or "").startswith("continue: auto-resolved")
        )
        if not should_auto_resolve(checkpoint.reason, previous_auto_resolutions):
            return workflow_run

        resolution = default_resolution(checkpoint.reason)
        self._checkpoint_service.resolve_checkpoint(
            checkpoint_id,
            resolution,
            "auto-resolved before stepping by checkpoint policy",
        )
        workflow_run.active_checkpoint_id = None
        workflow_run.status = WorkflowStatus.RUNNING
        workflow_run = apply_checkpoint_resolution(
            workflow_run,
            reason=checkpoint.reason,
            resolution=resolution,
        )
        workflow_run.updated_at = datetime.now(timezone.utc)
        self._store.save_workflow_run(workflow_run)
        return workflow_run

    def execute_stepping_workflow(
        self,
        slug: str,
        orchestrator_step_fn,
        user_input: str = "",
        article_input: ArticleWorkflowInput | None = None,
    ) -> ArticleWorkflowRun:
        """Execute a workflow already marked as stepping by a background worker."""
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            raise ValueError(f"Workflow not found: {slug}")

        if workflow_run.status != WorkflowStatus.STEPPING:
            raise ValueError(f"Workflow is not ready for background step: status is {workflow_run.status.value}")

        workflow_run = orchestrator_step_fn(workflow_run, user_input, article_input)
        workflow_run.updated_at = datetime.now(timezone.utc)
        self._store.save_workflow_run(workflow_run)
        return workflow_run

    def save_workflow_progress(self, workflow_run: ArticleWorkflowRun) -> None:
        """Persist an in-flight workflow progress snapshot."""
        workflow_run.updated_at = datetime.now(timezone.utc)
        self._store.save_workflow_run(workflow_run)

    def fail_stepping_workflow(self, slug: str, reason: str) -> ArticleWorkflowRun:
        """Mark an in-flight workflow as failed after background execution errors."""
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            raise ValueError(f"Workflow not found: {slug}")

        workflow_run.status = WorkflowStatus.FAILED
        workflow_run.last_blocked_reason = reason
        workflow_run.updated_at = datetime.now(timezone.utc)
        self._store.save_workflow_run(workflow_run)
        return workflow_run

    def retry_failed_workflow(self, slug: str) -> ArticleWorkflowRun:
        """Move a failed workflow back to running so its current step can be retried.

        The stage is intentionally left unchanged. This is for transient runtime
        failures such as provider configuration problems, where no article
        artifact was produced and the same actor should be run again.
        """
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            raise ValueError(f"Workflow not found: {slug}")

        if workflow_run.status != WorkflowStatus.FAILED:
            raise ValueError(
                f"Workflow retry is only available for failed workflows: status is {workflow_run.status.value}"
            )

        workflow_run.status = WorkflowStatus.RUNNING
        workflow_run.last_blocked_reason = None
        workflow_run.updated_at = datetime.now(timezone.utc)
        self._store.save_workflow_run(workflow_run)
        return workflow_run

    def list_artifacts(self, slug: str) -> list[Any]:
        """List all artifacts for a workflow.

        Args:
            slug: The workflow slug

        Returns:
            List of ArtifactMetadata objects
        """
        return self._article_store.list_artifacts(slug)

    def read_artifact(
        self,
        slug: str,
        artifact_type: str,
        round: int | None = None,
    ) -> str:
        """Read the content of an artifact.

        Args:
            slug: The workflow slug
            artifact_type: The type of artifact (e.g. "intent", "draft")
            round: The round number for versioned artifacts

        Returns:
            The artifact content as a string

        Raises:
            FileNotFoundError: If the artifact does not exist
        """
        return self._article_store.read_artifact(slug, artifact_type, round=round)

    def get_next_action(self, slug: str) -> WorkflowNextAction | None:
        """Get the next action for a workflow.

        Args:
            slug: The workflow slug

        Returns:
            WorkflowNextAction describing what to do next, or None if the
            workflow is in a terminal state
        """
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            return None

        if workflow_run.status == WorkflowStatus.WAITING_CHECKPOINT:
            checkpoint = self._checkpoint_service.load_checkpoint(
                workflow_run.active_checkpoint_id
            )
            if checkpoint:
                return WorkflowNextAction(
                    action_type="resolve_checkpoint",
                    description=f"Resolve checkpoint: {checkpoint.reason}",
                    agent=None,
                    stage=workflow_run.stage,
                    round=workflow_run.round,
                    checkpoint_id=checkpoint.checkpoint_id,
                )

        if workflow_run.status == WorkflowStatus.BLOCKED:
            return WorkflowNextAction(
                action_type="blocked",
                description=f"Workflow blocked: {workflow_run.last_blocked_reason or 'unknown reason'}",
                agent=None,
                stage=workflow_run.stage,
                round=workflow_run.round,
            )

        if workflow_run.status == WorkflowStatus.STEPPING:
            return WorkflowNextAction(
                action_type="step_in_progress",
                description=f"Workflow step is running: {workflow_run.current_agent or workflow_run.stage.value}",
                agent=workflow_run.current_agent,
                stage=workflow_run.stage,
                round=workflow_run.round,
            )

        if workflow_run.status == WorkflowStatus.WAITING_HUMAN:
            return WorkflowNextAction(
                action_type="answer_agent_question",
                description="Answer agent clarification question",
                agent=workflow_run.current_agent,
                stage=workflow_run.stage,
                round=workflow_run.round,
            )

        if workflow_run.status == WorkflowStatus.COMPLETED:
            return WorkflowNextAction(
                action_type="complete",
                description="Workflow completed",
                agent=None,
                stage=workflow_run.stage,
                round=workflow_run.round,
            )

        agent_name = self._next_agent_for_running_workflow(workflow_run)
        action_map = {
            "intent_clarifier": "Run intent clarifier",
            "researcher": "Run researcher",
            "planner": "Run planner",
            "contract_validator": "Run contract validator",
            "writer": "Run writer",
            "reviewer": "Run reviewer",
            "fact_checker": "Run fact checker",
            "finalizer": "Finalize article",
        }

        return WorkflowNextAction(
            action_type="run_agent",
            description=action_map.get(agent_name or "", f"Continue (stage: {workflow_run.stage.value})"),
            agent=agent_name,
            stage=workflow_run.stage,
            round=workflow_run.round,
        )

    def _next_agent_for_running_workflow(self, workflow_run: ArticleWorkflowRun) -> str | None:
        if workflow_run.stage == ArticleStage.PLAN_READY:
            slug = workflow_run.slug
            round_num = workflow_run.round
            if not self._article_store.artifact_exists(slug, "plan", round=round_num):
                return "planner"
            if not self._article_store.artifact_exists(slug, "plan_validation", round=round_num):
                return "contract_validator"
            return "writer"

        from app.workflows.article.spec import STAGE_TO_ACTOR

        return STAGE_TO_ACTOR.get(workflow_run.stage.value)

    def resolve_checkpoint(
        self,
        slug: str,
        resolution: str,
        feedback: str | None = None,
    ) -> ArticleWorkflowRun:
        """Resolve a workflow checkpoint.

        Args:
            slug: The workflow slug
            resolution: "continue", "rewrite", or "reject"
            feedback: Optional feedback message

        Returns:
            The updated workflow run

        Raises:
            ValueError: If the workflow doesn't exist or is not waiting for checkpoint
        """
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            raise ValueError(f"Workflow not found: {slug}")

        if workflow_run.status != WorkflowStatus.WAITING_CHECKPOINT:
            raise ValueError(f"Workflow is not waiting for checkpoint: status is {workflow_run.status.value}")

        checkpoint_id = workflow_run.active_checkpoint_id
        if not checkpoint_id:
            raise ValueError("No active checkpoint ID")

        checkpoint = self._checkpoint_service.load_checkpoint(checkpoint_id)
        if checkpoint is None:
            raise ValueError(f"Checkpoint not found: {checkpoint_id}")

        if resolution not in allowed_resolutions(checkpoint.reason):
            raise ValueError(
                f"Resolution '{resolution}' is not supported for checkpoint reason: {checkpoint.reason}"
            )

        if resolution in ("continue", "rewrite"):
            self._checkpoint_service.resolve_checkpoint(checkpoint_id, resolution, feedback)
        else:
            self._checkpoint_service.reject_checkpoint(checkpoint_id, feedback)

        workflow_run.active_checkpoint_id = None
        workflow_run.status = WorkflowStatus.RUNNING
        if feedback:
            workflow_run.human_feedback = feedback

        workflow_run = apply_checkpoint_resolution(
            workflow_run,
            reason=checkpoint.reason,
            resolution=resolution,  # type: ignore[arg-type]
        )

        workflow_run.updated_at = datetime.now(timezone.utc)
        self._store.save_workflow_run(workflow_run)
        return workflow_run

    def delete_workflow(self, slug: str) -> bool:
        """Delete a workflow by its slug.

        Args:
            slug: The workflow slug

        Returns:
            True if the workflow was deleted, False if it didn't exist
        """
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            return False

        # Gather runtime linkage before removing workflow metadata.
        run_ids = {
            entry.run_id for entry in workflow_run.run_history if entry.run_id
        }
        if workflow_run.latest_run_id:
            run_ids.add(workflow_run.latest_run_id)
        session_ids = {
            entry.session_id for entry in workflow_run.run_history if entry.session_id
        }
        session_ids.update(v for v in workflow_run.session_index.values() if v)

        deleted = self._store.delete_workflow_run(workflow_run.workflow_run_id)
        if deleted:
            self._store.delete_workflow_input(slug)
            self._delete_workflow_files(slug, run_ids, session_ids)
        return deleted

    def _delete_workflow_files(
        self,
        slug: str,
        run_ids: set[str],
        session_ids: set[str],
    ) -> None:
        """Best-effort cleanup of workflow-related files across stores."""
        runtime_base = self._store._workflows_dir.parent

        # Remove article artifacts for this slug (canonical layout only).
        article_dir = canonical_article_dir(self._article_store.base_dir, slug)
        if article_dir.exists() and article_dir.is_dir():
            shutil.rmtree(article_dir, ignore_errors=True)

        # Remove run/session snapshots and event logs for linked runtime ids.
        for run_id in run_ids:
            shutil.rmtree(runs_dir(runtime_base) / run_id, ignore_errors=True)
            shutil.rmtree(events_dir(runtime_base) / run_id, ignore_errors=True)
        for session_id in session_ids:
            shutil.rmtree(sessions_dir(runtime_base) / session_id, ignore_errors=True)

        # Remove approval records linked to this workflow's runs/sessions.
        approvals = approvals_dir(runtime_base)
        if approvals.exists():
            for path in approvals.glob("*.json"):
                try:
                    with path.open("r", encoding="utf-8") as f:
                        data = json.load(f)
                except (json.JSONDecodeError, OSError):
                    continue
                if data.get("run_id") in run_ids or data.get("session_id") in session_ids:
                    path.unlink(missing_ok=True)

    def submit_workflow_human_answer(self, slug: str, answer: str) -> ArticleWorkflowRun:
        """Submit an answer to a workflow-level agent question."""
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            raise ValueError(f"Workflow not found: {slug}")
        if workflow_run.status != WorkflowStatus.WAITING_HUMAN:
            raise ValueError(f"Workflow is not waiting for human input: status is {workflow_run.status.value}")
        if not answer.strip():
            raise ValueError("Human answer cannot be empty.")

        workflow_run.human_feedback = answer.strip()
        workflow_run.human_prompt = None
        workflow_run.selected_option_id = None
        workflow_run.status = WorkflowStatus.RUNNING
        workflow_run.updated_at = datetime.now(timezone.utc)
        self._store.save_workflow_run(workflow_run)
        return workflow_run

    def submit_detected_intent_answer(
        self,
        slug: str,
        prompt: str,
        answer: str,
        selected_option_id: str | None = None,
    ) -> ArticleWorkflowRun:
        """Submit an answer for an intent clarification detected after approval resume."""
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            self._emit_debug_event(
                event_type="workflow.intent_clarification.answer.rejected",
                run_id=None,
                payload={"slug": slug, "reason": "workflow_not_found"},
            )
            raise ValueError(f"Workflow not found: {slug}")
        self._emit_debug_event(
            event_type="workflow.intent_clarification.answer.submitted",
            run_id=workflow_run.latest_run_id,
            payload={
                "slug": slug,
                "workflow_run_id": workflow_run.workflow_run_id,
                "stage_before": workflow_run.stage.value,
                "status_before": workflow_run.status.value,
                "prompt_chars": len(prompt or ""),
                "answer_chars": len(answer or ""),
            },
        )
        if workflow_run.stage != ArticleStage.IDEA_RECEIVED:
            self._emit_debug_event(
                event_type="workflow.intent_clarification.answer.rejected",
                run_id=workflow_run.latest_run_id,
                payload={
                    "slug": slug,
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "reason": "invalid_stage",
                    "stage": workflow_run.stage.value,
                },
            )
            raise ValueError(
                f"Intent clarification answers are only valid at idea_received, "
                f"current stage is {workflow_run.stage.value}"
            )
        if not prompt.strip():
            self._emit_debug_event(
                event_type="workflow.intent_clarification.answer.rejected",
                run_id=workflow_run.latest_run_id,
                payload={
                    "slug": slug,
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "reason": "empty_prompt",
                },
            )
            raise ValueError("Intent clarification prompt cannot be empty.")
        if not answer.strip() and not (selected_option_id or "").strip():
            self._emit_debug_event(
                event_type="workflow.intent_clarification.answer.rejected",
                run_id=workflow_run.latest_run_id,
                payload={
                    "slug": slug,
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "reason": "empty_answer",
                },
            )
            raise ValueError("Human answer cannot be empty when no direction is selected.")

        selected = (selected_option_id or "").strip()
        answer_text = answer.strip()
        if selected:
            selected_line = f"Selected direction: {selected}"
            answer_text = f"{selected_line}\n\n{answer_text}" if answer_text else selected_line

        workflow_run.human_prompt = prompt.strip()
        workflow_run.human_feedback = answer_text
        workflow_run.selected_option_id = selected or None
        workflow_run.status = WorkflowStatus.RUNNING
        workflow_run.updated_at = datetime.now(timezone.utc)
        self._store.save_workflow_run(workflow_run)
        if selected:
            self._emit_debug_event(
                event_type="workflow.intent.option.selected",
                run_id=workflow_run.latest_run_id,
                payload={
                    "slug": slug,
                    "workflow_run_id": workflow_run.workflow_run_id,
                    "selected_option_id": selected,
                },
            )
        self._emit_debug_event(
            event_type="workflow.intent_clarification.answer.saved",
            run_id=workflow_run.latest_run_id,
            payload={
                "slug": slug,
                "workflow_run_id": workflow_run.workflow_run_id,
                "status_after": workflow_run.status.value,
                "stage_after": workflow_run.stage.value,
                "selected_option_id": selected or None,
            },
        )
        return workflow_run

    def _emit_debug_event(
        self,
        *,
        event_type: str,
        run_id: str | None,
        payload: dict[str, Any],
    ) -> None:
        self._event_store.append(
            Event(
                event_type=event_type,
                timestamp=datetime.now(timezone.utc),
                run_id=run_id,
                payload=payload,
            )
        )

    def bind_stage_skill(
        self,
        slug: str,
        stage: str,
        skill_id: str | None,
    ) -> WorkflowSkillConfig:
        """Bind (or unbind) a skill to a workflow stage.

        Args:
            slug: The workflow slug
            stage: The stage name (e.g. "plan_ready")
            skill_id: The skill id to bind, or None to unbind

        Returns:
            The updated WorkflowSkillConfig

        Raises:
            ValueError: If the workflow doesn't exist
        """
        workflow_run = self._store.load_by_slug(slug)
        if workflow_run is None:
            raise ValueError(f"Workflow not found: {slug}")

        skill_service = SkillService(
            registry=SkillRegistry(),
            config_store=SkillConfigStore(self._store._workflows_dir.parent),
            event_store=self._event_store,
        )
        return skill_service.bind_skill(
            workflow_run_id=workflow_run.workflow_run_id,
            stage=stage,
            skill_id=skill_id,
        )

    def workflow_exists(self, slug: str) -> bool:
        """Check if a workflow with the given slug exists.

        Args:
            slug: The workflow slug

        Returns:
            True if exists, False otherwise
        """
        return self._store.workflow_exists(slug)


@dataclass
class WorkflowNextAction:
    """Describes the next action to take for a workflow."""

    action_type: Literal[
        "run_agent",
        "resolve_checkpoint",
        "answer_agent_question",
        "step_in_progress",
        "blocked",
        "complete",
    ]
    description: str
    agent: str | None
    stage: ArticleStage
    round: int
    checkpoint_id: str | None = None
