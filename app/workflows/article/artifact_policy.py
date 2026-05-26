"""Artifact write policy for workflow actors.

Enforces stage/actor-specific fs_write boundaries as runtime invariants.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from app.storage.workflow_store import WorkflowStore
from app.tools.base import ToolExecutionError
from app.workflows.article.artifact_paths import artifact_relative_path
from app.workflows.article.models import ArticleStage


class ArtifactPolicyViolationError(ToolExecutionError):
    """Raised when an agent attempts to write an artifact outside policy."""


def _normalize_relative_path(path: str) -> str:
    raw = (path or "").strip().replace("\\", "/")
    if not raw:
        return raw
    norm = str(PurePosixPath(raw))
    if norm.startswith("./"):
        norm = norm[2:]
    return norm


def _expected_artifact_paths(
    slug: str,
    round_num: int,
    agent_name: str,
    *,
    stage: ArticleStage | None = None,
    contract_exists: bool = False,
    contract_revision_allowed: bool = False,
) -> set[str]:
    if agent_name == "intent_clarifier":
        return {artifact_relative_path(slug, "intent")}
    if agent_name == "researcher":
        return {artifact_relative_path(slug, "research")}
    if agent_name == "planner":
        if stage == ArticleStage.PLAN_READY:
            if round_num > 1:
                expected = {
                    artifact_relative_path(slug, "plan", round_num),
                }
                if contract_revision_allowed:
                    expected.add(artifact_relative_path(slug, "contract", round_num))
                return expected
            if contract_revision_allowed:
                return {
                    artifact_relative_path(slug, "plan", round_num),
                    artifact_relative_path(slug, "contract", round_num),
                }
            if contract_exists:
                return {artifact_relative_path(slug, "plan", round_num)}
            return {
                artifact_relative_path(slug, "plan", round_num),
                artifact_relative_path(slug, "contract", round_num),
            }
        return {
            artifact_relative_path(slug, "brief"),
            artifact_relative_path(slug, "plan", round_num),
            artifact_relative_path(slug, "contract", round_num),
        }
    if agent_name == "contract_validator":
        return {artifact_relative_path(slug, "plan_validation", round_num)}
    if agent_name == "writer":
        return {artifact_relative_path(slug, "draft", round_num)}
    if agent_name == "reviewer":
        return {artifact_relative_path(slug, "review", round_num)}
    if agent_name == "fact_checker":
        return {artifact_relative_path(slug, "fact_check", round_num)}
    if agent_name == "finalizer":
        return {artifact_relative_path(slug, "final")}
    return set()


def validate_fs_write_path(
    runtime_base: Path,
    workflow_run_id: str | None,
    agent_name: str | None,
    target_path: str,
) -> None:
    """Validate fs_write path against workflow actor artifact policy.

    Non-workflow sessions are ignored. Unknown agents are ignored.
    """
    if not workflow_run_id or not agent_name:
        return
    workflow = WorkflowStore(runtime_base).load_workflow_run(workflow_run_id)
    if workflow is None:
        return

    contract_path = runtime_base / "workspace" / artifact_relative_path(
        workflow.slug, "contract", workflow.round
    )
    expected = _expected_artifact_paths(
        workflow.slug,
        workflow.round,
        agent_name,
        stage=workflow.stage,
        contract_exists=contract_path.exists(),
        contract_revision_allowed=workflow.contract_revision_allowed,
    )
    if not expected:
        return

    normalized_target = _normalize_relative_path(target_path)
    if normalized_target in expected:
        return

    raise ArtifactPolicyViolationError(
        "Artifact policy violation: "
        f"agent '{agent_name}' at stage '{workflow.stage.value}' may write only {sorted(expected)}, "
        f"but received path '{normalized_target}'."
    )
