"""Checkpoint reason registry and resolution policy.

This module is the single source of truth for workflow checkpoint reasons,
their UI labels, allowed resolutions, and service-layer state transitions.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from app.workflows.article.models import ArticleStage, ArticleWorkflowRun

CheckpointResolution = Literal["continue", "rewrite", "reject"]
CheckpointAutomationMode = Literal["manual", "auto_continue"]


class CheckpointReason(StrEnum):
    """Known workflow checkpoint reasons."""

    PLAN_APPROVAL_REQUIRED = "plan_approval_required"
    CONTRACT_REVISION_REQUIRED = "contract_revision_required"
    RESEARCH_SOURCES_INSUFFICIENT = "research_sources_insufficient"
    PLAN_CARRYOVER_SOURCE_MISSING = "plan_carryover_source_missing"
    PLAN_CARRYOVER_MAPPING_MISSING = "plan_carryover_mapping_missing"
    PLAN_VALIDATION_RETRY_REQUIRED = "plan_validation_retry_required"
    PLAN_VALIDATION_ARTIFACT_MISSING = "plan_validation_artifact_missing"
    REQUIRED_ARTIFACT_MISSING = "required_artifact_missing"
    INTENT_CLARIFICATION_MAX_ROUNDS = "intent_clarification_max_rounds"
    REVIEW_FAILED = "review_failed"
    REVIEW_PASS_SUGGESTED_REWRITE = "review_pass_suggested_rewrite"
    FACT_CHECK_NEEDS_HUMAN_REVIEW = "fact_check_needs_human_review"


@dataclass(frozen=True)
class CheckpointPolicy:
    """User-facing and service-layer policy for one checkpoint reason."""

    reason: CheckpointReason
    label: str
    allowed_resolutions: tuple[CheckpointResolution, ...] = ("continue", "reject")
    default_resolution: CheckpointResolution = "continue"
    automation_mode: CheckpointAutomationMode = "manual"
    max_auto_resolutions: int = 0


CHECKPOINT_POLICIES: dict[str, CheckpointPolicy] = {
    CheckpointReason.PLAN_APPROVAL_REQUIRED.value: CheckpointPolicy(
        reason=CheckpointReason.PLAN_APPROVAL_REQUIRED,
        label="计划验证已通过，需要你批准计划后才能开始写 draft。",
    ),
    CheckpointReason.CONTRACT_REVISION_REQUIRED.value: CheckpointPolicy(
        reason=CheckpointReason.CONTRACT_REVISION_REQUIRED,
        label="验证认为合同或源基准可能需要改动，需要你决定是否允许改合同。",
    ),
    CheckpointReason.RESEARCH_SOURCES_INSUFFICIENT.value: CheckpointPolicy(
        reason=CheckpointReason.RESEARCH_SOURCES_INSUFFICIENT,
        label="研究来源不足，需要你决定是否继续或回退补来源。",
    ),
    CheckpointReason.PLAN_CARRYOVER_SOURCE_MISSING.value: CheckpointPolicy(
        reason=CheckpointReason.PLAN_CARRYOVER_SOURCE_MISSING,
        label="重做计划缺少上一轮诊断来源，需要你决定是否继续。",
    ),
    CheckpointReason.PLAN_CARRYOVER_MAPPING_MISSING.value: CheckpointPolicy(
        reason=CheckpointReason.PLAN_CARRYOVER_MAPPING_MISSING,
        label="重做计划缺少 failed_items 的 keep/fix 映射，需要你决定如何继续。",
    ),
    CheckpointReason.PLAN_VALIDATION_RETRY_REQUIRED.value: CheckpointPolicy(
        reason=CheckpointReason.PLAN_VALIDATION_RETRY_REQUIRED,
        label="计划验证仍未通过，但属于可修复的计划问题。continue 后会让 planner 继续按失败项修当前 plan。",
        automation_mode="auto_continue",
        max_auto_resolutions=3,
    ),
    CheckpointReason.PLAN_VALIDATION_ARTIFACT_MISSING.value: CheckpointPolicy(
        reason=CheckpointReason.PLAN_VALIDATION_ARTIFACT_MISSING,
        label="计划验证器完成了运行，但没有写出当前轮次的 plan-validation 文件，需要重跑验证器。",
        automation_mode="auto_continue",
        max_auto_resolutions=2,
    ),
    CheckpointReason.REQUIRED_ARTIFACT_MISSING.value: CheckpointPolicy(
        reason=CheckpointReason.REQUIRED_ARTIFACT_MISSING,
        label="智能体完成了运行，但没有写出本阶段要求的文件。当前系统没有自动重跑该智能体的能力。",
    ),
    CheckpointReason.INTENT_CLARIFICATION_MAX_ROUNDS.value: CheckpointPolicy(
        reason=CheckpointReason.INTENT_CLARIFICATION_MAX_ROUNDS,
        label="意图澄清次数已达到上限。若你已经填写澄清答案，系统会自动采用该答案继续。",
        automation_mode="auto_continue",
        max_auto_resolutions=1,
    ),
    CheckpointReason.REVIEW_FAILED.value: CheckpointPolicy(
        reason=CheckpointReason.REVIEW_FAILED,
        label="评审未通过，需要你决定是否进入下一轮重写。",
    ),
    CheckpointReason.REVIEW_PASS_SUGGESTED_REWRITE.value: CheckpointPolicy(
        reason=CheckpointReason.REVIEW_PASS_SUGGESTED_REWRITE,
        label="评审通过但建议重写，需要你决定继续或重写。",
        allowed_resolutions=("continue", "rewrite", "reject"),
        default_resolution="continue",
        automation_mode="auto_continue",
        max_auto_resolutions=1,
    ),
    CheckpointReason.FACT_CHECK_NEEDS_HUMAN_REVIEW.value: CheckpointPolicy(
        reason=CheckpointReason.FACT_CHECK_NEEDS_HUMAN_REVIEW,
        label="事实核验存在风险，需要你人工判断是否继续。",
    ),
}


def checkpoint_policy(reason: str) -> CheckpointPolicy | None:
    """Return the registered policy for a checkpoint reason, if known."""
    return CHECKPOINT_POLICIES.get(reason)


def checkpoint_label(reason: str) -> str:
    """Return the user-facing label for a checkpoint reason."""
    policy = checkpoint_policy(reason)
    if policy:
        return policy.label
    return f"需要人工决策：{reason}"


def allowed_resolutions(reason: str) -> tuple[CheckpointResolution, ...]:
    """Return allowed user decisions for a checkpoint reason."""
    policy = checkpoint_policy(reason)
    if policy:
        return policy.allowed_resolutions
    return ("continue", "reject")


def default_resolution(reason: str) -> CheckpointResolution:
    """Return the default resolution for a checkpoint reason."""
    policy = checkpoint_policy(reason)
    if policy:
        return policy.default_resolution
    return "continue"


def should_auto_resolve(reason: str, previous_auto_resolutions: int) -> bool:
    """Return whether this checkpoint reason should be resolved without human input."""
    policy = checkpoint_policy(reason)
    if policy is None:
        return False
    return (
        policy.automation_mode == "auto_continue"
        and previous_auto_resolutions < policy.max_auto_resolutions
    )


def apply_checkpoint_resolution(
    workflow_run: ArticleWorkflowRun,
    *,
    reason: str,
    resolution: CheckpointResolution,
) -> ArticleWorkflowRun:
    """Apply service/orchestrator state changes for a resolved checkpoint."""
    if resolution == "continue":
        if reason == CheckpointReason.PLAN_APPROVAL_REQUIRED.value:
            workflow_run.plan_approved = True
        elif reason == CheckpointReason.CONTRACT_REVISION_REQUIRED.value:
            workflow_run.contract_revision_allowed = True
            workflow_run.plan_approved = False
            workflow_run.stage = ArticleStage.PLAN_READY
        elif reason == CheckpointReason.PLAN_VALIDATION_RETRY_REQUIRED.value:
            workflow_run.plan_approved = False
            workflow_run.stage = ArticleStage.PLAN_READY
            workflow_run.max_plan_validation_rounds = max(
                workflow_run.max_plan_validation_rounds,
                workflow_run.plan_validation_round + 1,
            )
        elif reason == CheckpointReason.REVIEW_FAILED.value:
            workflow_run.round += 1
            workflow_run.stage = ArticleStage.PLAN_READY
            workflow_run.plan_approved = False
        elif reason == CheckpointReason.INTENT_CLARIFICATION_MAX_ROUNDS.value:
            workflow_run.human_prompt = None
            workflow_run.stage = ArticleStage.INTENT_READY

    if resolution == "rewrite":
        workflow_run.round += 1
        workflow_run.stage = ArticleStage.PLAN_READY
        workflow_run.plan_approved = False

    return workflow_run
