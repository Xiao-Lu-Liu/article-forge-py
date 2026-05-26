"""Article workflow stage state machine and transition rules.

Enforces the allowed transitions between ArticleStage values and round
increment rules. The orchestrator consults this module before advancing.
"""

from __future__ import annotations

from app.workflows.article.models import ArticleStage


# ------------------------------------------------------------------
# Allowed stage transitions
# ------------------------------------------------------------------

_ALLOWED_STAGE_TRANSITIONS: dict[ArticleStage, set[ArticleStage]] = {
    ArticleStage.IDEA_RECEIVED: {ArticleStage.INTENT_READY},
    ArticleStage.INTENT_READY: {ArticleStage.RESEARCH_READY},
    ArticleStage.RESEARCH_READY: {ArticleStage.BRIEF_READY},
    ArticleStage.BRIEF_READY: {ArticleStage.PLAN_READY},
    ArticleStage.PLAN_READY: {ArticleStage.DRAFT_READY},
    ArticleStage.DRAFT_READY: {ArticleStage.REVIEW_READY},
    ArticleStage.REVIEW_READY: {
        ArticleStage.FACT_CHECK_READY,
        ArticleStage.PLAN_READY,
    },
    ArticleStage.FACT_CHECK_READY: {
        ArticleStage.FINAL_READY,
        ArticleStage.PLAN_READY,
    },
    ArticleStage.FINAL_READY: set(),
}

# Stages that are terminal and cannot transition further.
_TERMINAL_STAGES: set[ArticleStage] = {ArticleStage.FINAL_READY}

# Stages that may trigger a workflow checkpoint before proceeding.
_CHECKPOINT_STAGES: set[ArticleStage] = {
    ArticleStage.INTENT_READY,
    ArticleStage.REVIEW_READY,
    ArticleStage.FACT_CHECK_READY,
}


def can_transition(from_stage: ArticleStage, to_stage: ArticleStage) -> bool:
    """Return True if ``to_stage`` is a legal next stage from ``from_stage``."""
    allowed = _ALLOWED_STAGE_TRANSITIONS.get(from_stage, set())
    return to_stage in allowed


def get_allowed_next_stages(stage: ArticleStage) -> set[ArticleStage]:
    """Return the set of stages that may legally follow ``stage``."""
    return _ALLOWED_STAGE_TRANSITIONS.get(stage, set()).copy()


def is_terminal_stage(stage: ArticleStage) -> bool:
    """Return True if ``stage`` is terminal (no further transitions)."""
    return stage in _TERMINAL_STAGES


def is_checkpoint_stage(stage: ArticleStage) -> bool:
    """Return True if the stage may require a workflow checkpoint."""
    return stage in _CHECKPOINT_STAGES


# ------------------------------------------------------------------
# Round rules
# ------------------------------------------------------------------

MAX_ROUNDS_DEFAULT = 3


def should_increment_round(
    from_stage: ArticleStage,
    to_stage: ArticleStage,
) -> bool:
    """Return True when transitioning back to PLAN_READY for a rewrite round.

    Auto-increment paths:
    - REVIEW_READY -> PLAN_READY
    - FACT_CHECK_READY -> PLAN_READY
    """
    if to_stage != ArticleStage.PLAN_READY:
        return False
    return from_stage in {ArticleStage.REVIEW_READY, ArticleStage.FACT_CHECK_READY}


def is_round_increment_allowed(current_round: int, max_rounds: int = MAX_ROUNDS_DEFAULT) -> bool:
    """Return True if the current round can be incremented without exceeding max."""
    return current_round < max_rounds


# ------------------------------------------------------------------
# Orchestrator helpers
# ------------------------------------------------------------------

def determine_next_stage(
    current_stage: ArticleStage,
    *,
    review_verdict: str | None = None,
    fact_check_risk: str | None = None,
    current_round: int = 1,
    max_rounds: int = MAX_ROUNDS_DEFAULT,
) -> ArticleStage | None:
    """Determine the next stage based on current stage and agent outcomes.

    Args:
        current_stage: The stage the workflow is currently in.
        review_verdict: "PASS" or "FAIL" when current_stage is REVIEW_READY.
        fact_check_risk: "low", "medium", or "high" when current_stage is FACT_CHECK_READY.
        current_round: The current round number.
        max_rounds: Maximum allowed rounds.

    Returns:
        The next ArticleStage, or None if no valid transition exists.
    """
    if current_stage == ArticleStage.REVIEW_READY:
        if review_verdict == "PASS":
            return ArticleStage.FACT_CHECK_READY
        if review_verdict == "FAIL":
            if is_round_increment_allowed(current_round, max_rounds):
                return ArticleStage.PLAN_READY
            return None
        return None

    if current_stage == ArticleStage.FACT_CHECK_READY:
        if fact_check_risk == "low":
            return ArticleStage.FINAL_READY
        if fact_check_risk in ("medium", "high"):
            if is_round_increment_allowed(current_round, max_rounds):
                return ArticleStage.PLAN_READY
            return None
        return None

    # For non-branching stages, use the single allowed transition.
    allowed = get_allowed_next_stages(current_stage)
    if len(allowed) == 1:
        return next(iter(allowed))

    return None
