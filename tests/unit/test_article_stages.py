"""Unit tests for article workflow stage state machine."""

from __future__ import annotations

import pytest

from app.workflows.article.models import ArticleStage
from app.workflows.article.stages import (
    MAX_ROUNDS_DEFAULT,
    can_transition,
    determine_next_stage,
    get_allowed_next_stages,
    is_round_increment_allowed,
    is_terminal_stage,
    should_increment_round,
)


class TestStageTransitionRules:
    """Pin: stage state machine allows only legal transitions (M3-D025~M3-D033)."""

    def test_linear_stages_have_single_next_stage(self) -> None:
        assert get_allowed_next_stages(ArticleStage.IDEA_RECEIVED) == {ArticleStage.INTENT_READY}
        assert get_allowed_next_stages(ArticleStage.INTENT_READY) == {ArticleStage.RESEARCH_READY}
        assert get_allowed_next_stages(ArticleStage.RESEARCH_READY) == {ArticleStage.BRIEF_READY}
        assert get_allowed_next_stages(ArticleStage.BRIEF_READY) == {ArticleStage.PLAN_READY}
        assert get_allowed_next_stages(ArticleStage.PLAN_READY) == {ArticleStage.DRAFT_READY}
        assert get_allowed_next_stages(ArticleStage.DRAFT_READY) == {ArticleStage.REVIEW_READY}

    def test_review_ready_and_fact_check_ready_have_two_branches(self) -> None:
        allowed_review = get_allowed_next_stages(ArticleStage.REVIEW_READY)
        assert allowed_review == {ArticleStage.FACT_CHECK_READY, ArticleStage.PLAN_READY}
        allowed_fact = get_allowed_next_stages(ArticleStage.FACT_CHECK_READY)
        assert allowed_fact == {ArticleStage.FINAL_READY, ArticleStage.PLAN_READY}

    def test_final_ready_is_terminal(self) -> None:
        assert is_terminal_stage(ArticleStage.FINAL_READY)
        assert get_allowed_next_stages(ArticleStage.FINAL_READY) == set()

    def test_illegal_transitions_are_rejected(self) -> None:
        assert not can_transition(ArticleStage.IDEA_RECEIVED, ArticleStage.DRAFT_READY)
        assert not can_transition(ArticleStage.PLAN_READY, ArticleStage.FINAL_READY)
        assert not can_transition(ArticleStage.REVIEW_READY, ArticleStage.DRAFT_READY)
        assert not can_transition(ArticleStage.FINAL_READY, ArticleStage.PLAN_READY)

    def test_legal_transitions_are_accepted(self) -> None:
        assert can_transition(ArticleStage.IDEA_RECEIVED, ArticleStage.INTENT_READY)
        assert can_transition(ArticleStage.PLAN_READY, ArticleStage.DRAFT_READY)
        assert can_transition(ArticleStage.REVIEW_READY, ArticleStage.FACT_CHECK_READY)
        assert can_transition(ArticleStage.REVIEW_READY, ArticleStage.PLAN_READY)


class TestRoundIncrementRules:
    """Pin: only review failure auto-increments round; round resets stay within bounds (M3-D034~M3-D036)."""

    def test_review_fail_increments_round(self) -> None:
        assert should_increment_round(ArticleStage.REVIEW_READY, ArticleStage.PLAN_READY)

    def test_other_transitions_do_not_increment_round(self) -> None:
        assert not should_increment_round(ArticleStage.PLAN_READY, ArticleStage.DRAFT_READY)
        assert not should_increment_round(ArticleStage.DRAFT_READY, ArticleStage.REVIEW_READY)
        assert not should_increment_round(ArticleStage.REVIEW_READY, ArticleStage.FACT_CHECK_READY)

    def test_round_increment_allowed_within_max(self) -> None:
        assert is_round_increment_allowed(1, MAX_ROUNDS_DEFAULT)
        assert is_round_increment_allowed(2, MAX_ROUNDS_DEFAULT)

    def test_round_increment_blocked_at_max(self) -> None:
        assert not is_round_increment_allowed(MAX_ROUNDS_DEFAULT, MAX_ROUNDS_DEFAULT)
        assert not is_round_increment_allowed(MAX_ROUNDS_DEFAULT + 1, MAX_ROUNDS_DEFAULT)


class TestDetermineNextStage:
    """Pin: determine_next_stage correctly branches on review and fact-check outcomes."""

    def test_review_pass_goes_to_fact_check(self) -> None:
        result = determine_next_stage(
            ArticleStage.REVIEW_READY,
            review_verdict="PASS",
        )
        assert result == ArticleStage.FACT_CHECK_READY

    def test_review_fail_with_room_increments_round(self) -> None:
        result = determine_next_stage(
            ArticleStage.REVIEW_READY,
            review_verdict="FAIL",
            current_round=1,
        )
        assert result == ArticleStage.PLAN_READY

    def test_review_fail_at_max_returns_none(self) -> None:
        result = determine_next_stage(
            ArticleStage.REVIEW_READY,
            review_verdict="FAIL",
            current_round=MAX_ROUNDS_DEFAULT,
        )
        assert result is None

    def test_fact_check_low_goes_to_final(self) -> None:
        result = determine_next_stage(
            ArticleStage.FACT_CHECK_READY,
            fact_check_risk="low",
        )
        assert result == ArticleStage.FINAL_READY

    def test_fact_check_medium_with_room_returns_plan_ready(self) -> None:
        result = determine_next_stage(
            ArticleStage.FACT_CHECK_READY,
            fact_check_risk="medium",
            current_round=1,
        )
        assert result == ArticleStage.PLAN_READY

    def test_fact_check_high_at_max_returns_none(self) -> None:
        result = determine_next_stage(
            ArticleStage.FACT_CHECK_READY,
            fact_check_risk="high",
            current_round=MAX_ROUNDS_DEFAULT,
        )
        assert result is None

    def test_linear_stage_advances_automatically(self) -> None:
        assert determine_next_stage(ArticleStage.IDEA_RECEIVED) == ArticleStage.INTENT_READY
        assert determine_next_stage(ArticleStage.PLAN_READY) == ArticleStage.DRAFT_READY
