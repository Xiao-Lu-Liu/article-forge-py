---
task_id: M4-TASK-001
milestone: M4
title: UX Surface - CLI and Streamlit UI
status: planned
pre_implementation_gate: full
in_scope_files:
  - app/cli/__init__.py
  - app/cli/main.py
  - app/cli/workflow.py
  - app/cli/run.py
  - app/cli/approval.py
  - app/service/__init__.py
  - app/service/workflow_service.py
  - app/service/runtime_service.py
  - app/ui/__init__.py
  - app/ui/main.py
  - app/ui/pages/__init__.py
  - app/ui/pages/dashboard.py
  - app/ui/pages/workflow_detail.py
  - app/ui/pages/run_detail.py
  - app/ui/pages/approval_center.py
  - app/ui/pages/settings.py
planned_tests:
  - test_cli_and_ui_show_consistent_workflow_status
  - test_approval_resolve_updates_both_run_and_approval_state
  - test_run_detail_events_match_event_log
  - test_workflow_persistence_across_restart
  - test_cli_approve_once_vs_always_different_behavior
---

# Task Artifact: M4 UX Surface

## Goal

实现 `afpy` CLI 工具和 Streamlit UI，使用户无需写代码即可：
- 创建、查看、推进、删除 article workflow
- 查看 run 详情和事件时间线
- 处理审批请求（approve/deny）

## Related Design Contracts

- M4-D001 through M4-D030 (see `docs/design/m4-ux-surface.md`)
- M4-T001 through M4-T005

## Planned Tests

See `planned_tests` in YAML frontmatter. Each must exist as a skeleton stub before production code is written.

## Design Notes

- 服务层是 CLI 和 UI 的唯一调用入口
- CLI/UI 不直接操作 store，只调用服务层
- `click` 依赖需加入 `pyproject.toml`
- Streamlit 使用 `st.navigation` 实现多页面
