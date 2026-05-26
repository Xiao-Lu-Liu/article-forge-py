from pathlib import Path

import pytest

from app.service.workflow_service import WorkflowService
from app.storage.workflow_store import WorkflowStore
from app.workflows.article.models import ArticleStage, WorkflowStatus


@pytest.fixture
def workflow_service(tmp_path: Path) -> WorkflowService:
    return WorkflowService(WorkflowStore(tmp_path))


def test_create_workflow_normalizes_trimmed_slug(workflow_service: WorkflowService) -> None:
    workflow = workflow_service.create_workflow("  my-article  ")
    assert workflow.slug == "my-article"


def test_create_workflow_accepts_chinese_slug(workflow_service: WorkflowService) -> None:
    workflow = workflow_service.create_workflow("  我的文章-01  ")

    assert workflow.slug == "我的文章-01"
    assert workflow_service.get_workflow("我的文章-01") is not None


@pytest.mark.parametrize(
    "slug,error_message",
    [
        ("", "Workflow slug cannot be empty."),
        ("  ", "Workflow slug cannot be empty."),
        ("ab", "Workflow slug must be 3-64 characters long."),
    ],
)
def test_create_workflow_rejects_invalid_slug(
    workflow_service: WorkflowService,
    slug: str,
    error_message: str,
) -> None:
    with pytest.raises(ValueError, match=error_message):
        workflow_service.create_workflow(slug)


def test_create_workflow_accepts_any_symbols(workflow_service: WorkflowService) -> None:
    """Slug validation no longer restricts character types."""
    for slug in (
        "A-BAD",
        "bad_slug",
        "bad slug",
        "bad.slug",
        "坏/路径",
        "../bad",
        "-bad",
        "bad-",
        "bad--slug",
        "a@b#c$d%",
    ):
        # Use a fresh service to avoid duplicate-slug errors.
        svc = WorkflowService(WorkflowStore(workflow_service._store._workflows_dir.parent))
        wf = svc.create_workflow(slug)
        assert wf.slug == slug


def test_create_workflow_rejects_duplicate_after_normalization(
    workflow_service: WorkflowService,
) -> None:
    workflow_service.create_workflow("my-article")
    with pytest.raises(ValueError, match="Workflow already exists: my-article"):
        workflow_service.create_workflow("  my-article ")


def test_retry_failed_workflow_returns_current_step_to_running(
    workflow_service: WorkflowService,
) -> None:
    workflow = workflow_service.create_workflow("my-article")
    workflow.status = WorkflowStatus.FAILED
    workflow.last_blocked_reason = "LLM provider not configured"
    workflow_service._store.save_workflow_run(workflow)

    retried = workflow_service.retry_failed_workflow("my-article")

    assert retried.status == WorkflowStatus.RUNNING
    assert retried.stage == workflow.stage
    assert retried.last_blocked_reason is None


def test_submit_detected_intent_answer_persists_feedback(
    workflow_service: WorkflowService,
) -> None:
    workflow = workflow_service.create_workflow("my-article")
    workflow.stage = ArticleStage.IDEA_RECEIVED
    workflow_service._store.save_workflow_run(workflow)

    updated = workflow_service.submit_detected_intent_answer(
        "my-article",
        "目标读者是谁？",
        "写给有 Python 经验的开发者。",
    )

    assert updated.status == WorkflowStatus.RUNNING
    assert updated.human_prompt == "目标读者是谁？"
    assert updated.human_feedback == "写给有 Python 经验的开发者。"


def test_submit_detected_intent_answer_accepts_selected_option_only(
    workflow_service: WorkflowService,
) -> None:
    workflow = workflow_service.create_workflow("my-article")
    workflow.stage = ArticleStage.IDEA_RECEIVED
    workflow_service._store.save_workflow_run(workflow)

    updated = workflow_service.submit_detected_intent_answer(
        "my-article",
        "请选择方向",
        "",
        selected_option_id="b",
    )

    assert updated.status == WorkflowStatus.RUNNING
    assert updated.human_prompt == "请选择方向"
    assert updated.human_feedback == "Selected direction: b"
    assert updated.selected_option_id == "b"


def test_submit_detected_intent_answer_rejects_empty_answer_and_option(
    workflow_service: WorkflowService,
) -> None:
    workflow = workflow_service.create_workflow("my-article")
    workflow.stage = ArticleStage.IDEA_RECEIVED
    workflow_service._store.save_workflow_run(workflow)

    with pytest.raises(
        ValueError,
        match="Human answer cannot be empty when no direction is selected.",
    ):
        workflow_service.submit_detected_intent_answer(
            "my-article",
            "请选择方向",
            "",
            selected_option_id="",
        )


def test_retry_failed_workflow_rejects_non_failed_workflow(
    workflow_service: WorkflowService,
) -> None:
    workflow_service.create_workflow("my-article")

    with pytest.raises(ValueError, match="only available for failed workflows"):
        workflow_service.retry_failed_workflow("my-article")


def test_begin_workflow_step_marks_workflow_as_stepping(
    workflow_service: WorkflowService,
) -> None:
    workflow_service.create_workflow("my-article")

    workflow = workflow_service.begin_workflow_step("my-article")

    assert workflow.status == WorkflowStatus.STEPPING


def test_begin_workflow_step_auto_resolves_intent_max_round_checkpoint(
    workflow_service: WorkflowService,
) -> None:
    workflow = workflow_service.create_workflow("my-article")
    checkpoint = workflow_service._checkpoint_service.create_checkpoint(
        workflow_run_id=workflow.workflow_run_id,
        stage=ArticleStage.IDEA_RECEIVED,
        round=1,
        reason="intent_clarification_max_rounds",
        prompt="Intent clarification exceeded max rounds.",
    )
    workflow.status = WorkflowStatus.WAITING_CHECKPOINT
    workflow.stage = ArticleStage.IDEA_RECEIVED
    workflow.active_checkpoint_id = checkpoint.checkpoint_id
    workflow.human_prompt = "请确认目标读者"
    workflow.human_feedback = "写给 Python AI 应用开发者。"
    workflow_service._store.save_workflow_run(workflow)

    updated = workflow_service.begin_workflow_step("my-article")

    assert updated.status == WorkflowStatus.STEPPING
    assert updated.stage == ArticleStage.INTENT_READY
    assert updated.active_checkpoint_id is None
    assert updated.human_prompt is None


def test_step_workflow_rejects_workflow_already_stepping(
    workflow_service: WorkflowService,
) -> None:
    workflow_service.create_workflow("my-article")
    workflow_service.begin_workflow_step("my-article")

    with pytest.raises(ValueError, match="status is stepping"):
        workflow_service.step_workflow("my-article")


def test_execute_stepping_workflow_persists_orchestrator_result(
    workflow_service: WorkflowService,
) -> None:
    workflow_service.create_workflow("my-article")
    workflow_service.begin_workflow_step("my-article")

    def fake_step(workflow, user_input, article_input):
        workflow.status = WorkflowStatus.RUNNING
        workflow.current_agent = "intent_clarifier"
        return workflow

    workflow = workflow_service.execute_stepping_workflow("my-article", fake_step)

    assert workflow.status == WorkflowStatus.RUNNING
    assert workflow.current_agent == "intent_clarifier"


def test_fail_stepping_workflow_records_recoverable_failure(
    workflow_service: WorkflowService,
) -> None:
    workflow_service.create_workflow("my-article")
    workflow_service.begin_workflow_step("my-article")

    workflow = workflow_service.fail_stepping_workflow("my-article", "worker lost")

    assert workflow.status == WorkflowStatus.FAILED
    assert workflow.last_blocked_reason == "worker lost"


def test_resolve_checkpoint_rewrite_moves_to_plan_ready_and_increments_round(
    workflow_service: WorkflowService,
) -> None:
    workflow = workflow_service.create_workflow("my-article")
    checkpoint = workflow_service._checkpoint_service.create_checkpoint(
        workflow_run_id=workflow.workflow_run_id,
        stage=ArticleStage.REVIEW_READY,
        round=workflow.round,
        reason="review_pass_suggested_rewrite",
        prompt="Rewrite?",
    )
    workflow.status = WorkflowStatus.WAITING_CHECKPOINT
    workflow.stage = ArticleStage.REVIEW_READY
    workflow.active_checkpoint_id = checkpoint.checkpoint_id
    workflow_service._store.save_workflow_run(workflow)

    updated = workflow_service.resolve_checkpoint("my-article", "rewrite", "apply suggestions")

    assert updated.status == WorkflowStatus.RUNNING
    assert updated.stage == ArticleStage.PLAN_READY
    assert updated.round == 2
    assert updated.human_feedback == "apply suggestions"


def test_resolve_checkpoint_rewrite_rejected_for_other_reasons(
    workflow_service: WorkflowService,
) -> None:
    workflow = workflow_service.create_workflow("my-article")
    checkpoint = workflow_service._checkpoint_service.create_checkpoint(
        workflow_run_id=workflow.workflow_run_id,
        stage=ArticleStage.REVIEW_READY,
        round=workflow.round,
        reason="review_failed",
        prompt="Continue?",
    )
    workflow.status = WorkflowStatus.WAITING_CHECKPOINT
    workflow.stage = ArticleStage.REVIEW_READY
    workflow.active_checkpoint_id = checkpoint.checkpoint_id
    workflow_service._store.save_workflow_run(workflow)

    with pytest.raises(ValueError, match="Resolution 'rewrite' is not supported"):
        workflow_service.resolve_checkpoint("my-article", "rewrite")


def test_resolve_checkpoint_plan_approval_marks_plan_approved(
    workflow_service: WorkflowService,
) -> None:
    workflow = workflow_service.create_workflow("my-article")
    checkpoint = workflow_service._checkpoint_service.create_checkpoint(
        workflow_run_id=workflow.workflow_run_id,
        stage=ArticleStage.PLAN_READY,
        round=workflow.round,
        reason="plan_approval_required",
        prompt="Approve plan?",
    )
    workflow.status = WorkflowStatus.WAITING_CHECKPOINT
    workflow.stage = ArticleStage.PLAN_READY
    workflow.active_checkpoint_id = checkpoint.checkpoint_id
    workflow.plan_approved = False
    workflow_service._store.save_workflow_run(workflow)

    updated = workflow_service.resolve_checkpoint("my-article", "continue")

    assert updated.status == WorkflowStatus.RUNNING
    assert updated.stage == ArticleStage.PLAN_READY
    assert updated.plan_approved is True


def test_resolve_checkpoint_plan_validation_retry_extends_retry_budget(
    workflow_service: WorkflowService,
) -> None:
    workflow = workflow_service.create_workflow("my-article")
    checkpoint = workflow_service._checkpoint_service.create_checkpoint(
        workflow_run_id=workflow.workflow_run_id,
        stage=ArticleStage.PLAN_READY,
        round=2,
        reason="plan_validation_retry_required",
        prompt="Retry plan repair?",
    )
    workflow.status = WorkflowStatus.WAITING_CHECKPOINT
    workflow.stage = ArticleStage.PLAN_READY
    workflow.round = 2
    workflow.active_checkpoint_id = checkpoint.checkpoint_id
    workflow.plan_approved = True
    workflow.plan_validation_round = 3
    workflow.max_plan_validation_rounds = 2
    workflow_service._store.save_workflow_run(workflow)

    updated = workflow_service.resolve_checkpoint("my-article", "continue")

    assert updated.status == WorkflowStatus.RUNNING
    assert updated.stage == ArticleStage.PLAN_READY
    assert updated.plan_approved is False
    assert updated.plan_validation_round == 3
    assert updated.max_plan_validation_rounds == 4
