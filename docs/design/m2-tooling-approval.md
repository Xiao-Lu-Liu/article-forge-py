# M2 Tooling + Approval 设计文档

> 状态：已完成实现并锁定行为测试

## 背景

M2 负责补齐 Claude Code 风格 Runtime 的关键能力，让模型输出不再只停留在文本，而是能通过工具调用访问文件、请求审批并恢复执行。

M1 已建立 Session/Run/Event/State 的最小可运行骨架；M2 在此基础上增加工具路由、审批服务和恢复执行。

## 目标

- 建立 tool router
- 建立 approval service
- 落地 `fs_read`、`fs_write`、`human_input`
- 为 `web_search` 预留稳定接口
- 支持审批通过后恢复 run

## 非目标

- 不做完整文章 workflow
- 不做 CLI/Streamlit 页面
- 不扩展 shell/browser/python 工具

## 模块设计

- [design_id: M2-D001] `tool_router`：根据 tool call 分发到具体工具
- [design_id: M2-D002] `approval_service`：生成审批请求
- [design_id: M2-D003] `approval_service`：处理决议
- [design_id: M2-D004] `approval_service`：恢复执行
- [design_id: M2-D005] `workspace_manager`：限定可访问路径边界
- [design_id: M2-D006] `fs_read`：只读白名单路径
- [design_id: M2-D007] `fs_write`：写入前必须审批
- [design_id: M2-D008] `fs_write`：审批后执行真实写入
- [design_id: M2-D009] `human_input`：触发业务层等待
- [design_id: M2-D010] `human_input`：状态机接入 runtime
- [design_id: M2-D011] `web_search`：M2 只提供稳定接口骨架

## 数据与状态

- `ApprovalRequest`
  - `approval_id`
  - `run_id`
  - `session_id`
  - `scope`
  - `status`
  - `payload`
- Run 新状态：
  - [design_id: M2-D012] `WAITING_APPROVAL`
  - [design_id: M2-D013] `WAITING_HUMAN`
- [design_id: M2-D014] `ApprovalRequest` 作为审批持久化模型

## 输入输出与数据流

1. provider 返回 tool call
2. `tool_router` 解析工具名与参数
3. 若工具需要审批，创建 `ApprovalRequest`
4. run 进入 `WAITING_APPROVAL`
5. 用户批准后，approval service 恢复 run
6. 工具结果写回 session，再继续后续 turn

## 关键设计决策

### always-allow 范围

- [design_id: M2-D018] `APPROVED_ALWAYS` 查询作用于 `(tool_name, run_id, 具体资源路径)` 的组合。
- [design_id: M2-D019] 同一 Run 内对同一文件的多次写入只需审批一次；M2 阶段缓存在 `ApprovalService` 内存中，进程重启后失效。

### web_search 策略

M2 只做接口骨架，`WebSearchTool.execute()` 抛出 `NotImplementedError`，但 `ToolRouter` 和 `ApprovalService` 已能处理 `WEB_SEARCH` scope 的审批流。M3 接入 Researcher agent 时再实现真实搜索后端。

### 恢复机制

- [design_id: M2-D020] Resume 继续使用同一 `run_id`。
- [design_id: M2-D021] 待执行的 `ToolCall` 序列化在 `Run.current_step` 中持久化。
- [design_id: M2-D022] `Run.current_step` 的持久化类型必须与序列化结构一致。
- [design_id: M2-D017] `resume_run()` 恢复后必须先回到 `RUNNING` 再继续 turn loop。

## 错误与恢复

- [design_id: M2-D015] 审批请求创建后，run 进入 `WAITING_APPROVAL`
- [design_id: M2-D016] `human_input` 触发后，run 进入 `WAITING_HUMAN`
- [design_id: M2-D023] 审批拒绝时，run 进入 `FAILED`
- 恢复失败时，保留 approval 和失败事件供排查
- `always allow` 的作用域先固定在设计阶段，避免实现时漂移

## Tests that pin behavior

- [test_id: M2-T001] `test_fs_write_produces_approval_request_before_real_write`：fs_write 在真实写入前必须先产生 approval.requested 事件
- [test_id: M2-T002] `test_run_resumes_after_approval_and_completes_write`：APPROVED_ONCE 后 resume_run 继续同一 run_id，文件被写入，run 达到 COMPLETED
- [test_id: M2-T003] `test_run_does_not_continue_after_rejection`：DENIED 后 run 为 FAILED，文件未写入，无后续 LLM turn
- [test_id: M2-T004] `test_read_outside_whitelist_is_blocked`：fs_read 越界路径被阻止
- [test_id: M2-T005] `test_approval_records_queryable_per_workflow_run`：同一 run 的审批记录可被独立查询
- [test_id: M2-T006] `test_tool_result_in_history_with_multiturn`：工具执行后 session messages 包含 role="tool"
- [test_id: M2-T007] `test_run_resumes_from_same_run_id_not_new_run`：resume_run 使用同一 run_id，事件 log 含 run.resumed 而非 run.created
- [test_id: M2-T008] `test_append_first_on_approval_path`：approval.requested 事件必须先于 WAITING_APPROVAL 状态落盘
- [test_id: M2-T009] `test_always_allow_skips_second_approval_in_same_run`：APPROVED_ALWAYS 后同 run 同路径不会重复审批
- [test_id: M2-T010] `test_human_input_sets_run_to_waiting_human`：human_input 会把 run 切到 WAITING_HUMAN
- [test_id: M2-T011] `test_human_input_can_be_resumed_after_human_response`：人工输入补回后，WAITING_HUMAN run 可继续完成

## 测试与验收

- 单元测试：
  - tool router 分发
  - approval request 状态变化
  - 白名单路径校验
- 集成测试：
  - `fs_write` 触发审批
  - 批准后恢复执行
  - 拒绝后中断执行
- 验收标准：
  - 写文件前一定产生 `approval.requested`
  - 批准后 run 自动恢复
  - 拒绝后不会继续执行

## Validator Checklist

- 审批是否真正阻断执行
- 文件权限与通用权限是否分层
- approval service 与 UI 是否解耦
- 拒绝反馈是否可被后续链路消费
