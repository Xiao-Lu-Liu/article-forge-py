# justification:
#   reason: "initial acceptance test skeleton for M3-T002 review-fail retry path"
#   design_id: "M3-T002"
#   is_design_change: false
"""Acceptance test for M3-T002: review fail returns to next round plan.

This test verifies that when a review fails, the workflow automatically
transitions to PLAN_READY with round incremented by 1.

test_id: M3-T002
public_entrypoint: ArticleOrchestrator.step
"""

import pytest


def test_review_fail_returns_to_next_round_plan():
    """Review fail 后回到 PLAN_READY，round 递增。

    Observable behavior:
    - workflow status becomes RUNNING after checkpoint resolution
    - workflow stage becomes PLAN_READY
    - workflow round increments to 2

    This test must NOT:
    - manually mutate workflow stage (wf.stage = ...)
    - manually mutate round (wf.round = ...)
    - call private methods (._xxx)
    - bypass public_entrypoint
    """
    pytest.skip("TODO: implement with real ArticleOrchestrator")
