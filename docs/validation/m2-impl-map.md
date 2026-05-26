# M2 Design To Implementation Map

> This file is machine-checked against `docs/design/m2-tooling-approval.md`.
> Format:
> - code refs: `- [x] M2-D001 -> \`path/to/file.py::Class.member\``
> - test refs: `- [x] M2-T001 -> \`test_name\``

## Design Contracts

- [x] M2-D001 -> `app/runtime/tool_router.py::ToolRouter.dispatch`
- [x] M2-D002 -> `app/runtime/approval_service.py::ApprovalService.request_approval`
- [x] M2-D003 -> `app/runtime/approval_service.py::ApprovalService.resolve`
- [x] M2-D004 -> `app/runtime/approval_service.py::ApprovalService._resume_run`
- [x] M2-D005 -> `app/runtime/workspace_manager.py::WorkspaceManager.resolve_and_validate`
- [x] M2-D006 -> `app/tools/fs_read.py::FsReadTool.execute`
- [x] M2-D007 -> `app/tools/fs_write.py::FsWriteTool.execute`
- [x] M2-D008 -> `app/tools/fs_write.py::FsWriteTool.execute_approved`
- [x] M2-D009 -> `app/tools/human_input.py::HumanInputTool.execute`
- [x] M2-D010 -> `app/runtime/run_engine.py::RunEngine._handle_tool_calls`
- [x] M2-D011 -> `app/tools/web_search.py::WebSearchTool.execute`
- [x] M2-D012 -> `app/runtime/models.py::RunStatus.WAITING_APPROVAL`
- [x] M2-D013 -> `app/runtime/models.py::RunStatus.WAITING_HUMAN`
- [x] M2-D014 -> `app/runtime/models.py::ApprovalRequest`
- [x] M2-D015 -> `app/runtime/run_lifecycle.py::RunLifecycle.mark_waiting_approval`
- [x] M2-D016 -> `app/runtime/run_lifecycle.py::RunLifecycle.mark_waiting_human`
- [x] M2-D017 -> `app/runtime/run_lifecycle.py::RunLifecycle.mark_resumed`
- [x] M2-D018 -> `app/runtime/approval_service.py::ApprovalService.is_always_allowed`
- [x] M2-D019 -> `app/runtime/approval_service.py::ApprovalService.resolve`
- [x] M2-D020 -> `app/runtime/run_engine.py::RunEngine.resume_run`
- [x] M2-D021 -> `app/runtime/run_engine.py::RunEngine._serialize_tool_call`
- [x] M2-D022 -> `app/runtime/models.py::Run.current_step`
- [x] M2-D023 -> `app/runtime/approval_service.py::ApprovalService.resolve`

## Pinned Tests

- [x] M2-T001 -> `test_fs_write_produces_approval_request_before_real_write`
- [x] M2-T002 -> `test_run_resumes_after_approval_and_completes_write`
- [x] M2-T003 -> `test_run_does_not_continue_after_rejection`
- [x] M2-T004 -> `test_read_outside_whitelist_is_blocked`
- [x] M2-T005 -> `test_approval_records_queryable_per_workflow_run`
- [x] M2-T006 -> `test_tool_result_in_history_with_multiturn`
- [x] M2-T007 -> `test_run_resumes_from_same_run_id_not_new_run`
- [x] M2-T008 -> `test_append_first_on_approval_path`
- [x] M2-T009 -> `test_always_allow_skips_second_approval_in_same_run`
- [x] M2-T010 -> `test_human_input_sets_run_to_waiting_human`
- [x] M2-T011 -> `test_human_input_can_be_resumed_after_human_response`
