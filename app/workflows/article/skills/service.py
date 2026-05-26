"""SkillService: high-level orchestration of skill resolution and prompt injection.

Wires together SkillRegistry, SkillConfigStore, SkillGuard, and PromptComposer.
Emits observability events for binding and resolution outcomes.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.runtime.event_store import EventStore
from app.runtime.models import Event
from app.workflows.article.skills.config_store import SkillConfigStore
from app.workflows.article.skills.guard import SkillGuard
from app.workflows.article.skills.models import (
    SkillResolutionResult,
    WorkflowSkillConfig,
)
from app.workflows.article.skills.prompt_composer import PromptComposer
from app.workflows.article.skills.registry import SkillRegistry


class SkillService:
    """Service for runtime skill resolution and prompt injection.

    Responsibilities:
    - Resolve skills for a given workflow + stage.
    - Compose prompts with skill guidance layered on top.
    - Persist stage-to-skill bindings.
    - Emit lifecycle events.

    Not responsible for:
    - Deciding which stage is active (Orchestrator).
    - Direct LLM interaction (RunEngine).
    """

    def __init__(
        self,
        registry: SkillRegistry,
        config_store: SkillConfigStore,
        event_store: EventStore | None = None,
    ) -> None:
        self._registry = registry
        self._config_store = config_store
        self._event_store = event_store
        self._guard = SkillGuard(registry)

    def get_prompt_for_stage(
        self,
        workflow_run_id: str,
        stage: str,
        base_prompt: str,
    ) -> tuple[str, SkillResolutionResult]:
        """Return (prompt, resolution_result) for the given stage.

        If no skill is bound, or resolution fails, returns the base_prompt
        unchanged and a result with ``resolved=False``.
        """
        config = self._config_store.load(workflow_run_id)
        skill_id = config.stage_skill_map.get(stage)

        if not skill_id:
            return base_prompt, SkillResolutionResult(resolved=True)

        resolution = self._guard.resolve(stage, skill_id)

        if resolution.resolved and resolution.skill_prompt is not None:
            prompt, warning = PromptComposer.compose(
                base_prompt,
                resolution.skill_prompt,
                skill_id,
            )
            payload: dict = {
                "workflow_run_id": workflow_run_id,
                "stage": stage,
                "skill_id": skill_id,
            }
            if warning:
                payload["warning"] = warning
            self._emit_event("workflow.skill.applied", workflow_run_id, payload)
            if warning:
                self._emit_event("workflow.skill.fallback", workflow_run_id, {
                    "workflow_run_id": workflow_run_id,
                    "stage": stage,
                    "reason": warning,
                })
            return prompt, resolution

        # Resolution failed
        self._emit_event(
            "workflow.skill.resolve_failed",
            workflow_run_id,
            {
                "workflow_run_id": workflow_run_id,
                "stage": stage,
                "skill_id": skill_id,
                "reason": resolution.fallback_reason,
            },
        )
        self._emit_event(
            "workflow.skill.fallback",
            workflow_run_id,
            {
                "workflow_run_id": workflow_run_id,
                "stage": stage,
                "reason": resolution.fallback_reason,
            },
        )
        return base_prompt, resolution

    def bind_skill(
        self,
        workflow_run_id: str,
        stage: str,
        skill_id: str | None,
    ) -> WorkflowSkillConfig:
        """Bind (or unbind) a skill to a stage for a workflow.

        Persist the config and emit ``workflow.skill.bound`` event.
        """
        config = self._config_store.load(workflow_run_id)
        if skill_id:
            config.stage_skill_map[stage] = skill_id
        else:
            config.stage_skill_map.pop(stage, None)
        config.updated_at = datetime.now(timezone.utc)
        self._config_store.save(config)

        self._emit_event(
            "workflow.skill.bound",
            workflow_run_id,
            {
                "workflow_run_id": workflow_run_id,
                "stage": stage,
                "skill_id": skill_id,
                "current_map": dict(config.stage_skill_map),
            },
        )
        return config

    def _emit_event(
        self,
        event_type: str,
        workflow_run_id: str,
        payload: dict,
    ) -> None:
        if self._event_store is None:
            return
        self._event_store.append(
            Event(
                event_type=event_type,
                timestamp=datetime.now(timezone.utc),
                run_id="",
                session_id="",
                payload=payload,
            )
        )
