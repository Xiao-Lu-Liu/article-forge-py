# justification:
#   reason: "initial acceptance test skeleton for M4-T004 workflow persistence"
#   design_id: "M4-T004"
#   is_design_change: false
"""Acceptance test for M4-T004: workflow persistence across restart.

This test verifies that workflow state persists and can be recovered
after a simulated restart.

test_id: M4-T004
public_entrypoint: WorkflowService.create_workflow
"""

import tempfile
from pathlib import Path

import pytest

from app.service.workflow_service import WorkflowService
from app.storage.workflow_store import WorkflowStore


def test_workflow_persistence_across_restart():
    """重启后 workflow 状态可恢复.

    Observable behavior:
    - workflow created before restart is retrievable after restart
    - workflow status, stage, round are preserved

    This test must NOT:
    - bypass public_entrypoint
    - call private methods
    - directly mutate persisted workflow
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        base = Path(tmpdir)

        # Phase 1: Create a workflow before "restart"
        store1 = WorkflowStore(base)
        service1 = WorkflowService(store1)

        workflow = service1.create_workflow("test-persist")
        assert workflow.slug == "test-persist"
        assert workflow.stage.value == "idea_received"
        assert workflow.round == 1

        # Phase 2: Simulate restart by creating a new store pointing to the same base
        store2 = WorkflowStore(base)
        service2 = WorkflowService(store2)

        # Phase 3: Verify the workflow can be retrieved
        retrieved = service2.get_workflow("test-persist")
        assert retrieved is not None
        assert retrieved.slug == "test-persist"
        assert retrieved.stage.value == "idea_received"
        assert retrieved.round == 1
        assert retrieved.workflow_run_id == workflow.workflow_run_id
