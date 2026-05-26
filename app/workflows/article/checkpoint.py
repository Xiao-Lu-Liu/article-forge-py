"""Workflow checkpoint service.

Manages business-layer checkpoints that require human decision. These are
distinct from runtime tool approvals (ApprovalRequest). The service owns
checkpoint creation, resolution, and persistence.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.workflows.article.models import (
    ArticleStage,
    CheckpointStatus,
    WorkflowCheckpoint,
)


@dataclass
class CheckpointService:
    """Creates, resolves, and persists WorkflowCheckpoint objects.

    Responsibilities:
    - Create WorkflowCheckpoint objects and persist them.
    - Record checkpoint resolution decisions.
    - Load checkpoints for recovery.

    Not responsible for:
    - Workflow stage transitions (Orchestrator coordinates that).
    - Runtime approval persistence (ApprovalService handles that).
    """

    base_dir: Path

    def _checkpoints_dir(self) -> Path:
        path = self.base_dir / "runtime" / "workflows" / "checkpoints"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _checkpoint_path(self, checkpoint_id: str) -> Path:
        return self._checkpoints_dir() / f"{checkpoint_id}.json"

    def create_checkpoint(
        self,
        workflow_run_id: str,
        stage: ArticleStage,
        round: int,
        reason: str,
        prompt: str,
    ) -> WorkflowCheckpoint:
        """Create a new pending checkpoint and persist it."""
        checkpoint = WorkflowCheckpoint(
            checkpoint_id=str(uuid4()),
            workflow_run_id=workflow_run_id,
            stage=stage,
            round=round,
            reason=reason,
            prompt=prompt,
            status=CheckpointStatus.PENDING,
            created_at=datetime.now(timezone.utc),
        )
        self._save(checkpoint)
        return checkpoint

    def resolve_checkpoint(
        self,
        checkpoint_id: str,
        resolution: str,
        feedback: str | None = None,
    ) -> WorkflowCheckpoint:
        """Resolve a pending checkpoint.

        Args:
            checkpoint_id: The id of the pending checkpoint.
            resolution: The human decision (e.g. "continue", "retry", "abort").
            feedback: Optional feedback message.

        Returns:
            The updated WorkflowCheckpoint.

        Raises:
            ValueError: If the checkpoint does not exist or is not PENDING.
        """
        checkpoint = self.load_checkpoint(checkpoint_id)
        if checkpoint is None:
            raise ValueError(f"Checkpoint {checkpoint_id} not found.")
        if checkpoint.status != CheckpointStatus.PENDING:
            raise ValueError(
                f"Checkpoint {checkpoint_id} is already resolved ({checkpoint.status.value})."
            )

        checkpoint.status = CheckpointStatus.RESOLVED
        checkpoint.resolution = resolution
        if feedback:
            checkpoint.resolution = f"{resolution}: {feedback}"
        checkpoint.resolved_at = datetime.now(timezone.utc)
        self._save(checkpoint)
        return checkpoint

    def reject_checkpoint(
        self,
        checkpoint_id: str,
        resolution: str | None = None,
    ) -> WorkflowCheckpoint:
        """Mark a checkpoint as rejected."""
        checkpoint = self.load_checkpoint(checkpoint_id)
        if checkpoint is None:
            raise ValueError(f"Checkpoint {checkpoint_id} not found.")
        if checkpoint.status != CheckpointStatus.PENDING:
            raise ValueError(
                f"Checkpoint {checkpoint_id} is already resolved ({checkpoint.status.value})."
            )

        checkpoint.status = CheckpointStatus.REJECTED
        checkpoint.resolution = resolution
        checkpoint.resolved_at = datetime.now(timezone.utc)
        self._save(checkpoint)
        return checkpoint

    def load_checkpoint(self, checkpoint_id: str) -> WorkflowCheckpoint | None:
        """Load a checkpoint from durable storage."""
        path = self._checkpoint_path(checkpoint_id)
        if not path.exists():
            return None
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return self._from_dict(data)

    def list_pending(self) -> list[WorkflowCheckpoint]:
        """Return all pending checkpoints."""
        results: list[WorkflowCheckpoint] = []
        for path in self._checkpoints_dir().glob("*.json"):
            checkpoint = self.load_checkpoint(path.stem)
            if checkpoint and checkpoint.status == CheckpointStatus.PENDING:
                results.append(checkpoint)
        return results

    def list_for_workflow(self, workflow_run_id: str) -> list[WorkflowCheckpoint]:
        """Return all checkpoints for a given workflow run."""
        results: list[WorkflowCheckpoint] = []
        for path in self._checkpoints_dir().glob("*.json"):
            checkpoint = self.load_checkpoint(path.stem)
            if checkpoint and checkpoint.workflow_run_id == workflow_run_id:
                results.append(checkpoint)
        return sorted(results, key=lambda c: c.created_at)

    # ------------------------------------------------------------------
    # Persistence helpers
    # ------------------------------------------------------------------

    def _save(self, checkpoint: WorkflowCheckpoint) -> None:
        path = self._checkpoint_path(checkpoint.checkpoint_id)
        data = {
            "checkpoint_id": checkpoint.checkpoint_id,
            "workflow_run_id": checkpoint.workflow_run_id,
            "stage": checkpoint.stage.value,
            "round": checkpoint.round,
            "reason": checkpoint.reason,
            "prompt": checkpoint.prompt,
            "status": checkpoint.status.value,
            "resolution": checkpoint.resolution,
            "created_at": checkpoint.created_at.isoformat(),
            "resolved_at": checkpoint.resolved_at.isoformat() if checkpoint.resolved_at else None,
        }
        with path.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    @staticmethod
    def _from_dict(data: dict[str, Any]) -> WorkflowCheckpoint:
        return WorkflowCheckpoint(
            checkpoint_id=data["checkpoint_id"],
            workflow_run_id=data["workflow_run_id"],
            stage=ArticleStage(data["stage"]),
            round=data["round"],
            reason=data["reason"],
            prompt=data["prompt"],
            status=CheckpointStatus(data["status"]),
            resolution=data.get("resolution"),
            created_at=datetime.fromisoformat(data["created_at"]),
            resolved_at=datetime.fromisoformat(data["resolved_at"]) if data.get("resolved_at") else None,
        )
