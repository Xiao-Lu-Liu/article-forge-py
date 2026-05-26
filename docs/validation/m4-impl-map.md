# M4 UX Surface — Implementation Map

## Design -> Code References

### Module Structure
- [x] M4-D001 -> `app/cli/main.py::afpy`
- [x] M4-D002 -> `app/service/workflow_service.py::WorkflowService`
- [x] M4-D003 -> `app/ui/main.py::get_workflow_service`

### CLI
- [x] M4-D007 -> `app/cli/workflow.py::workflow_create`
- [x] M4-D007 -> `app/cli/workflow.py::workflow_create`
- [x] M4-D008 -> `app/cli/workflow.py::workflow_list`
- [x] M4-D009 -> `app/cli/workflow.py::workflow_status`
- [x] M4-D010 -> `app/cli/workflow.py::workflow_next`
- [x] M4-D011 -> `app/cli/workflow.py::workflow_delete`
- [x] M4-D012 -> `app/cli/run.py::run_inspect`
- [x] M4-D013 -> `app/cli/run.py::run_list`
- [x] M4-D014 -> `app/cli/approval.py::approval_list`
- [x] M4-D015 -> `app/cli/approval.py::approval_approve`
- [x] M4-D016 -> `app/cli/approval.py::approval_approve`
- [x] M4-D017 -> `app/cli/approval.py::approval_deny`

### Service Layer
- [x] M4-D005 -> `app/service/workflow_service.py::WorkflowService`
- [x] M4-D006 -> `app/service/runtime_service.py::RuntimeService`
- [x] M4-D023 -> `app/service/workflow_service.py::WorkflowService`
- [x] M4-D024 -> `app/service/workflow_service.py::WorkflowService.step_workflow`
- [x] M4-D025 -> `app/service/workflow_service.py::WorkflowService`
- [x] M4-D026 -> `app/service/workflow_service.py::WorkflowService`

### UI Pages
- [x] M4-D018 -> `app/ui/pages/dashboard.py::render`
- [x] M4-D019 -> `app/ui/pages/workflow_detail.py::render`
- [x] M4-D020 -> `app/ui/pages/run_detail.py::render`
- [x] M4-D021 -> `app/ui/pages/workflow_detail.py::render`
- [x] M4-D022 -> `app/ui/pages/settings.py::render`

### Storage
- [x] M4-D004 -> `app/storage/workflow_store.py::WorkflowStore`
- [x] M4-D027 -> `app/service/workflow_service.py::WorkflowService.create_workflow`
- [x] M4-D028 -> `app/service/runtime_service.py::RuntimeService.get_approval`

### Error Handling
- [x] M4-D029 -> `app/service/workflow_service.py::WorkflowService.step_workflow`
- [x] M4-D030 -> `app/service/workflow_service.py::WorkflowService.step_workflow`

## Test -> Code References

- [x] M4-T001 -> `test_cli_and_ui_show_consistent_workflow_status`
- [x] M4-T002 -> `test_approval_resolve_updates_both_run_and_approval_state`
- [x] M4-T003 -> `test_run_detail_events_match_event_log`
- [x] M4-T004 -> `test_workflow_persistence_across_restart`
- [x] M4-T005 -> `test_cli_approve_once_vs_always_different_behavior`
