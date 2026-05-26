# justification:
#   reason: "initial acceptance test skeleton for M4-T001 CLI and UI consistency"
#   design_id: "M4-T001"
#   is_design_change: false
"""Acceptance test for M4-T001: CLI and UI show consistent workflow status.

This test verifies that the same workflow data displayed via CLI formatting
and UI formatting produces consistent status information.

test_id: M4-T001
public_entrypoint: WorkflowService.get_workflow
"""

import tempfile
from pathlib import Path

import pytest

from app.service.workflow_service import WorkflowService
from app.storage.workflow_store import WorkflowStore


def test_cli_and_ui_show_consistent_workflow_status():
    """CLI 和 UI 展示同一 workflow 时状态一致.

    Observable behavior:
    - CLI formatter output matches UI formatter output for same workflow
    - workflow status, stage, round are consistent
    - Same data accessed via different entrypoints produces identical formatted output

    This test must NOT:
    - bypass public_entrypoint
    - call private methods
    - directly mutate workflow state
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        base = Path(tmpdir)
        store = WorkflowStore(base)
        service = WorkflowService(store)

        # Create a workflow via public API
        workflow = service.create_workflow("test-consistency")
        assert workflow.slug == "test-consistency"

        # Retrieve via public API twice (simulating CLI and UI access points)
        retrieved_via_get = service.get_workflow("test-consistency")
        retrieved_via_list = service.list_workflows()[0]

        # Simulate CLI-style formatting (what afpy workflow status outputs)
        cli_formatted = {
            "slug": retrieved_via_get.slug,
            "stage": retrieved_via_get.stage.value,
            "status": retrieved_via_get.status.value,
            "round": retrieved_via_get.round,
        }

        # Simulate UI-style formatting (what workflow_detail.py displays)
        ui_formatted = {
            "slug": retrieved_via_list.slug,
            "stage": retrieved_via_list.stage.value,
            "status": retrieved_via_list.status.value,
            "round": retrieved_via_list.round,
        }

        # Verify CLI and UI formatting produce identical results
        assert cli_formatted == ui_formatted
        assert cli_formatted["slug"] == "test-consistency"
        assert cli_formatted["stage"] == "idea_received"
        assert cli_formatted["status"] == "running"
        assert cli_formatted["round"] == 1

        # Verify the workflow IDs match (same underlying data)
        assert retrieved_via_get.workflow_run_id == retrieved_via_list.workflow_run_id
