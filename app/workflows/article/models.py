"""Article workflow data models.

Defines the identity boundaries and state contracts for ArticleWorkflowRun,
WorkflowStatus, ArticleStage, WorkflowCheckpoint, and ArtifactMetadata.
These models are intentionally plain dataclasses so that they can be persisted
and restored without hidden in-process state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


class WorkflowStatus(StrEnum):
    """Lifecycle states for an ArticleWorkflowRun.

    These track the workflow execution lifecycle, distinct from ArticleStage
    which tracks article content progress.
    """

    QUEUED = "queued"
    RUNNING = "running"
    STEPPING = "stepping"
    WAITING_HUMAN = "waiting_human"
    WAITING_CHECKPOINT = "waiting_checkpoint"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    FAILED = "failed"


class ArticleStage(StrEnum):
    """Content progress stages for an article.

    These represent the article's editorial progress, driven by agent outputs
    and orchestrator decisions.
    """

    IDEA_RECEIVED = "idea_received"
    INTENT_READY = "intent_ready"
    RESEARCH_READY = "research_ready"
    BRIEF_READY = "brief_ready"
    PLAN_READY = "plan_ready"
    DRAFT_READY = "draft_ready"
    REVIEW_READY = "review_ready"
    FACT_CHECK_READY = "fact_check_ready"
    FINAL_READY = "final_ready"


class CheckpointStatus(StrEnum):
    """Resolution states for a WorkflowCheckpoint."""

    PENDING = "pending"
    RESOLVED = "resolved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


@dataclass
class WorkflowCheckpoint:
    """A business-layer checkpoint requiring human decision.

    Responsibilities:
    - Capture what business decision is needed and why.
    - Track resolution status and timing for audit.

    Not responsible for:
    - Runtime tool approval (ApprovalRequest handles that).
    - Workflow stage transitions (Orchestrator coordinates that).
    """

    checkpoint_id: str
    workflow_run_id: str
    stage: ArticleStage
    round: int
    reason: str
    prompt: str
    status: CheckpointStatus = CheckpointStatus.PENDING
    resolution: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    resolved_at: datetime | None = None


@dataclass
class ArtifactMetadata:
    """Metadata for a single artifact file."""

    artifact_type: str
    file_name: str
    round: int | None = None
    produced_by: str = ""
    run_id: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class RunHistoryEntry:
    """One entry in the workflow run history.

    Appended by the orchestrator after each step to maintain an audit trail
    linking workflow progress to runtime evidence.
    """

    stage: ArticleStage
    round: int
    agent: str
    run_id: str
    session_id: str
    produced_artifacts: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class ArticleWorkflowRun:
    """A business-level workflow instance for one article.

    Responsibilities:
    - Track the article's editorial stage, round, and workflow status.
    - Maintain runtime linkage via session_index, run_history, and latest_run_id.
    - Record active checkpoint for resumption.

    Not responsible for:
    - Runtime event/state persistence (runtime stores handle that).
    - Tool execution (RunEngine handles that).
    """

    workflow_run_id: str
    slug: str
    status: WorkflowStatus = WorkflowStatus.QUEUED
    stage: ArticleStage = ArticleStage.IDEA_RECEIVED
    round: int = 1
    current_agent: str | None = None
    latest_run_id: str | None = None
    active_checkpoint_id: str | None = None
    artifact_index: list[ArtifactMetadata] = field(default_factory=list)
    session_index: dict[str, str] = field(default_factory=dict)
    run_history: list[RunHistoryEntry] = field(default_factory=list)
    input_ref: str | None = None  # Points to the slug of the persisted ArticleWorkflowInput
    last_blocked_reason: str | None = None
    human_feedback: str | None = None
    human_prompt: str | None = None
    clarification_round: int = 0
    max_clarification_rounds: int = 2
    selected_option_id: str | None = None
    recommended_option_id: str | None = None
    intent_protocol_version: str | None = None
    # Contract-first workflow fields (M6)
    plan_validation_round: int = 0
    plan_approved: bool = False
    max_plan_validation_rounds: int = 2
    contract_revision_allowed: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dict for JSON persistence."""
        return {
            "workflow_run_id": self.workflow_run_id,
            "slug": self.slug,
            "status": self.status.value,
            "stage": self.stage.value,
            "round": self.round,
            "current_agent": self.current_agent,
            "latest_run_id": self.latest_run_id,
            "active_checkpoint_id": self.active_checkpoint_id,
            "artifact_index": [
                {
                    "artifact_type": a.artifact_type,
                    "file_name": a.file_name,
                    "round": a.round,
                    "produced_by": a.produced_by,
                    "run_id": a.run_id,
                    "created_at": a.created_at.isoformat(),
                }
                for a in self.artifact_index
            ],
            "session_index": self.session_index,
            "run_history": [
                {
                    "stage": h.stage.value,
                    "round": h.round,
                    "agent": h.agent,
                    "run_id": h.run_id,
                    "session_id": h.session_id,
                    "produced_artifacts": h.produced_artifacts,
                    "created_at": h.created_at.isoformat(),
                }
                for h in self.run_history
            ],
            "input_ref": self.input_ref,
            "last_blocked_reason": self.last_blocked_reason,
            "human_feedback": self.human_feedback,
            "human_prompt": self.human_prompt,
            "clarification_round": self.clarification_round,
            "max_clarification_rounds": self.max_clarification_rounds,
            "selected_option_id": self.selected_option_id,
            "recommended_option_id": self.recommended_option_id,
            "intent_protocol_version": self.intent_protocol_version,
            "plan_validation_round": self.plan_validation_round,
            "plan_approved": self.plan_approved,
            "max_plan_validation_rounds": self.max_plan_validation_rounds,
            "contract_revision_allowed": self.contract_revision_allowed,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ArticleWorkflowRun:
        """Deserialize from a plain dict."""
        return cls(
            workflow_run_id=data["workflow_run_id"],
            slug=data["slug"],
            status=WorkflowStatus(data["status"]),
            stage=ArticleStage(data["stage"]),
            round=data["round"],
            current_agent=data.get("current_agent"),
            latest_run_id=data.get("latest_run_id"),
            active_checkpoint_id=data.get("active_checkpoint_id"),
            artifact_index=[
                ArtifactMetadata(
                    artifact_type=a["artifact_type"],
                    file_name=a["file_name"],
                    round=a.get("round"),
                    produced_by=a.get("produced_by", ""),
                    run_id=a.get("run_id"),
                    created_at=datetime.fromisoformat(a["created_at"]),
                )
                for a in data.get("artifact_index", [])
            ],
            session_index=data.get("session_index", {}),
            run_history=[
                RunHistoryEntry(
                    stage=ArticleStage(h["stage"]),
                    round=h["round"],
                    agent=h["agent"],
                    run_id=h["run_id"],
                    session_id=h["session_id"],
                    produced_artifacts=h.get("produced_artifacts", []),
                    created_at=datetime.fromisoformat(h["created_at"]),
                )
                for h in data.get("run_history", [])
            ],
            input_ref=data.get("input_ref"),
            last_blocked_reason=data.get("last_blocked_reason"),
            human_feedback=data.get("human_feedback"),
            human_prompt=data.get("human_prompt"),
            clarification_round=int(data.get("clarification_round", 0) or 0),
            max_clarification_rounds=int(data.get("max_clarification_rounds", 2) or 2),
            selected_option_id=data.get("selected_option_id"),
            recommended_option_id=data.get("recommended_option_id"),
            intent_protocol_version=data.get("intent_protocol_version"),
            plan_validation_round=int(data.get("plan_validation_round", 0) or 0),
            plan_approved=bool(data.get("plan_approved", False)),
            max_plan_validation_rounds=int(data.get("max_plan_validation_rounds", 2) or 2),
            contract_revision_allowed=bool(data.get("contract_revision_allowed", False)),
            created_at=datetime.fromisoformat(data["created_at"]),
            updated_at=datetime.fromisoformat(data["updated_at"]),
        )
