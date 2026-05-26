"""Data models for the skill subsystem.

Pure dataclasses with no runtime dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class SkillMeta:
    """Metadata for a local SKILL.md file.

    Responsibilities:
    - Identify a skill and its location on disk.
    - Declare which workflow stages the skill is compatible with.

    Not responsible for:
    - Parsing the skill instruction payload (PromptComposer handles that).
    - Runtime resolution (SkillGuard handles that).
    """

    skill_id: str
    name: str
    path: str
    summary: str
    allowed_stages: list[str] = field(default_factory=list)
    version: str | None = None


@dataclass
class WorkflowSkillConfig:
    """Per-workflow stage-to-skill binding configuration.

    Responsibilities:
    - Persist the mapping from stage names to skill_ids for one workflow.

    Not responsible for:
    - Skill availability validation (SkillGuard).
    - Prompt composition (PromptComposer).
    """

    workflow_run_id: str
    stage_skill_map: dict[str, str] = field(default_factory=dict)
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_run_id": self.workflow_run_id,
            "stage_skill_map": dict(self.stage_skill_map),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorkflowSkillConfig:
        return cls(
            workflow_run_id=data["workflow_run_id"],
            stage_skill_map=dict(data.get("stage_skill_map", {})),
            updated_at=datetime.fromisoformat(data["updated_at"]),
        )


@dataclass
class SkillResolutionResult:
    """Result of attempting to resolve a skill for a stage.

    Responsibilities:
    - Communicate whether skill resolution succeeded and why it failed.
    - Carry the resolved skill prompt when successful.

    Not responsible for:
    - Deciding fallback policy (SkillService handles that).
    """

    resolved: bool
    skill_id: str | None = None
    skill_prompt: str | None = None
    fallback_reason: str | None = None
