from app.workflows.article.checkpoint_policy import (
    CHECKPOINT_POLICIES,
    CheckpointReason,
    allowed_resolutions,
    apply_checkpoint_resolution,
    checkpoint_label,
    default_resolution,
    should_auto_resolve,
)
from app.workflows.article.models import ArticleStage, ArticleWorkflowRun


def test_all_checkpoint_reasons_have_registered_policy() -> None:
    assert set(CHECKPOINT_POLICIES) == {reason.value for reason in CheckpointReason}


def test_checkpoint_policy_drives_label_and_allowed_resolutions() -> None:
    assert "计划验证仍未通过" in checkpoint_label("plan_validation_retry_required")
    assert "没有写出本阶段要求的文件" in checkpoint_label("required_artifact_missing")
    assert allowed_resolutions("review_pass_suggested_rewrite") == (
        "continue",
        "rewrite",
        "reject",
    )
    assert allowed_resolutions("unknown_reason") == ("continue", "reject")
    assert default_resolution("review_pass_suggested_rewrite") == "continue"
    assert should_auto_resolve("required_artifact_missing", previous_auto_resolutions=0) is False
    assert should_auto_resolve("required_artifact_missing", previous_auto_resolutions=2) is False
    assert should_auto_resolve("plan_approval_required", previous_auto_resolutions=0) is False


def test_plan_validation_retry_policy_extends_retry_budget() -> None:
    workflow = ArticleWorkflowRun(
        workflow_run_id="w1",
        slug="s1",
        stage=ArticleStage.PLAN_READY,
        round=2,
        plan_validation_round=3,
        max_plan_validation_rounds=2,
        plan_approved=True,
    )

    updated = apply_checkpoint_resolution(
        workflow,
        reason=CheckpointReason.PLAN_VALIDATION_RETRY_REQUIRED.value,
        resolution="continue",
    )

    assert updated.stage == ArticleStage.PLAN_READY
    assert updated.plan_approved is False
    assert updated.max_plan_validation_rounds == 4
