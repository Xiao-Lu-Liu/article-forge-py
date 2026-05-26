# justification:
#   reason: "initial acceptance test skeleton for M3-T001 workflow vs runtime checkpoint boundary"
#   design_id: "M3-T001"
#   is_design_change: false
"""Acceptance test for M3-T001: workflow checkpoint is distinct from runtime checkpoint.

This test verifies that workflow checkpoints and runtime checkpoints are truly
separate mechanisms, not conflated implementations.

test_id: M3-T001
public_entrypoint: ArticleOrchestrator.step
"""

import pytest


def test_workflow_checkpoint_is_distinct_from_runtime_checkpoint():
    """Workflow checkpoint 和 runtime checkpoint 是两类不同状态与对象。

    Observable behavior:
    - workflow checkpoint creates WorkflowCheckpoint object
    - runtime checkpoint creates ApprovalRequest object
    - workflow status becomes WAITING_CHECKPOINT (not WAITING_APPROVAL)
    - checkpoint resolution restores workflow to RUNNING status

    This test must NOT:
    - use runtime approval mechanism for workflow checkpoint
    - conflate WorkflowCheckpoint with ApprovalRequest
    - manually set wf.status to bypass checkpoint
    - call private methods (._xxx)
    """
    pytest.skip("TODO: implement with real ArticleOrchestrator and WorkflowCheckpoint")
