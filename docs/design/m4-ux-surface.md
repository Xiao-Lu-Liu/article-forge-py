# M4 UX Surface 设计文档

> 状态：ready for implementation

## 背景

M3 之后，系统已有可工作的 Runtime Core（M1-M2）和 Article Workflow MVP（M3），但用户只能通过写 Python 代码驱动 workflow。这限制了非技术用户的上手门槛，也缺少统一的审批交互界面。

M4 的目标是将"可操作层"落地，提供 CLI 和 Streamlit UI 两套交互界面，让用户可以在不写代码的情况下完成创建文章、审批、推进、查看状态等操作。

## 目标

- 提供 `afpy` CLI 工具，支持 workflow、run、approval 的查看和操作
- 提供 Streamlit UI 页面，包括 Dashboard、Workflow Detail、Run Detail、Approval Center、Settings
- CLI 和 UI 共享同一服务层（Service Layer），保证行为一致性
- UI 不持有独立业务逻辑，只做可视化与交互转发

## 非目标

- 不引入新的底层执行模型（M4 只做薄封装）
- 不实现多用户认证和权限体系（M5 之后才考虑）
- 不实现复杂的可视化图表（Dashboard 只展示核心状态）

## 模块设计

- [design_id: M4-D001] `app/cli/`：CLI 命令入口，使用 Click 框架
- [design_id: M4-D002] `app/service/`：服务层，封装 workflow 和 runtime 操作
- [design_id: M4-D003] `app/ui/`：Streamlit UI 页面
- [design_id: M4-D004] `app/storage/workflow_store.py`：ArticleWorkflowRun 持久化

## 数据与状态

### WorkflowService

- [design_id: M4-D005] `WorkflowService`
  - `create_workflow(slug)` → `ArticleWorkflowRun`
  - `get_workflow(slug)` → `ArticleWorkflowRun | None`
  - `list_workflows()` → `list[ArticleWorkflowRun]`
  - `step_workflow(slug)` → `ArticleWorkflowRun`
  - `delete_workflow(slug)` → `bool`

### RuntimeService

- [design_id: M4-D006] `RuntimeService`
  - `get_run(run_id)` → `Run | None`
  - `get_events(run_id)` → `list[Event]`
  - `list_pending_approvals()` → `list[ApprovalRequest]`
  - `resolve_approval(approval_id, resolution)` → `ApprovalRequest`

## CLI Commands

- [design_id: M4-D007] `afpy workflow create <slug>`：创建新文章 workflow
- [design_id: M4-D008] `afpy workflow list`：列出所有 workflow
- [design_id: M4-D009] `afpy workflow status <slug>`：查看 workflow 状态
- [design_id: M4-D010] `afpy workflow next <slug>`：推进 workflow 到下一步
- [design_id: M4-D011] `afpy workflow delete <slug>`：删除 workflow
- [design_id: M4-D012] `afpy run inspect <run_id>`：查看 run 详情
- [design_id: M4-D013] `afpy run list`：列出所有 run
- [design_id: M4-D014] `afpy approval list`：列出待审批项
- [design_id: M4-D015] `afpy approval approve <approval_id>`：批准（默认 once）
- [design_id: M4-D016] `afpy approval approve <approval_id> --always`：持久批准
- [design_id: M4-D017] `afpy approval deny <approval_id>`：拒绝

## UI Pages

- [design_id: M4-D018] Dashboard (`app/ui/pages/dashboard.py`)：展示所有 workflow 概览、待审批数、状态统计
- [design_id: M4-D019] Workflow Detail (`app/ui/pages/workflow_detail.py`)：展示单个 workflow 的 stage、round、artifacts、操作按钮
- [design_id: M4-D020] Run Detail (`app/ui/pages/run_detail.py`)：展示 run 事件时间线、状态、错误信息
- [design_id: M4-D021] Approval Center (`app/ui/pages/approval_center.py`)：展示待审批项列表，支持 approve/deny 操作
- [design_id: M4-D022] Settings (`app/ui/pages/settings.py`)：配置管理（LLM provider、存储路径等）

## WorkflowStatus Transition Table

| Current status | Trigger | Next status | Side effects | Recovery semantics |
|---|---|---|---|---|
| `IDLE` | `workflow create` | `RUNNING` | 创建 `ArticleWorkflowRun` | restart-safe |
| `RUNNING` | orchestrator step completes | `RUNNING` | 更新 stage/round | continue from persisted state |
| `RUNNING` | 等待 approval | `WAITING_APPROVAL` | 创建 `ApprovalRequest` | resume through approval resolution |
| `WAITING_APPROVAL` | approval granted | `RUNNING` | 恢复 run | 同一 `run_id` |
| `WAITING_APPROVAL` | approval denied | `BLOCKED` | 记录拒绝原因 | 需要人工干预 |
| `RUNNING` | 达到终态 | `COMPLETED` | 记录完成状态 | terminal |
| `RUNNING` | 不可恢复错误 | `FAILED` | 记录错误原因 | terminal |
| `BLOCKED` | 修复后手动继续 | `RUNNING` | 重新进入 orchestrator | 从修复点继续 |

## State Diagram

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> RUNNING: workflow create
    RUNNING --> RUNNING: step complete
    RUNNING --> WAITING_APPROVAL: approval required
    WAITING_APPROVAL --> RUNNING: approved
    WAITING_APPROVAL --> BLOCKED: denied
    RUNNING --> COMPLETED: final artifact
    RUNNING --> FAILED: unrecoverable error
    BLOCKED --> RUNNING: manual resume
```

## 服务层设计

### 约束

- [design_id: M4-D023] 服务层方法是 CLI 和 UI 的唯一调用入口
- [design_id: M4-D024] 服务层内部调用 `ArticleOrchestrator.step()` 和 `ApprovalService.resolve()`
- [design_id: M4-D025] 服务层不包含 UI 特有的展示逻辑
- [design_id: M4-D026] CLI/UI 只调用服务层，不直接操作 store

### Workflow 创建流程

```
CLI: afpy workflow create my-article
  → WorkflowService.create_workflow(slug)
    → ArticleWorkflowRun(slug=my-article, stage=IDEA_RECEIVED)
    → WorkflowStore.save_workflow_run()
    → return workflow_run
```

### Workflow 推进流程

```
CLI: afpy workflow next my-article
  → WorkflowService.step_workflow(slug)
    → WorkflowStore.load_workflow_by_slug(slug)
    → ArticleOrchestrator.step(workflow_run)
    → WorkflowStore.save_workflow_run(updated_workflow_run)
    → return updated_workflow_run
```

### Approval 处理流程

```
CLI: afpy approval approve <approval_id>
  → ApprovalService.resolve(approval_id, APPROVED_ONCE)
    → RunEngine.resume_run()  # via callback
    → return approval
```

## 错误与恢复

- [design_id: M4-D027] workflow_slug 不存在时提示 "Workflow not found: <slug>"
- [design_id: M4-D028] approval 已解决时提示 "Approval already resolved"
- [design_id: M4-D029] workflow 处于 BLOCKED/FAILED 状态时提示 "Workflow cannot be stepped"
- [design_id: M4-D030] 推进时 orchestrator 返回 fail action 时提示具体错误原因

## Tests that pin behavior

- [test_id: M4-T001] `test_cli_and_ui_show_consistent_workflow_status`：同一 workflow 在 CLI 和 UI 展示一致
- [test_id: M4-T002] `test_approval_resolve_updates_both_run_and_approval_state`：审批处理后状态一致
- [test_id: M4-T003] `test_run_detail_events_match_event_log`：Run Detail 事件顺序与 event log 一致
- [test_id: M4-T004] `test_workflow_persistence_across_restart`：重启后 workflow 状态可恢复
- [test_id: M4-T005] `test_cli_approve_once_vs_always_different_behavior`：`--always` 和默认行为有区别

## 测试与验收

- 单元测试：
  - WorkflowService CRUD 操作
  - RuntimeService 查询操作
  - CLI 命令解析
- 集成测试：
  - CLI workflow create → list → status 完整流程
  - UI dashboard 展示所有 workflow
  - Approval center 处理审批
- e2e：
  - CLI 创建 workflow 并推进
  - UI 创建 workflow 并审批
- 验收标准：
  - CLI 和 UI 对同一 workflow 展示结果一致
  - approval 处理后 run 和 approval state 同时更新
  - 重启后 workflow 状态可恢复

## Validator Checklist

- [ ] CLI 与 UI 是否共享同一服务层入口（`WorkflowService`、`RuntimeService`）
- [ ] 是否存在双份业务逻辑（workflow 推进逻辑只在 `ArticleOrchestrator` 中）
- [ ] 权限交互是否展示了文件路径、host 或风险提示等关键上下文
- [ ] WorkflowStore 是否正确持久化 `ArticleWorkflowRun` 到 `runtime/workflows/`
- [ ] CLI/UI 是否只调用服务层，不直接操作 store
- [ ] `afpy workflow create` 是否正确创建并持久化 workflow
- [ ] `afpy workflow next` 是否调用 orchestrator.step() 并保存
- [ ] approval 审批后 run 是否使用同一 run_id 恢复
