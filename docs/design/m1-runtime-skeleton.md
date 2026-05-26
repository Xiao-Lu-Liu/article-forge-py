# M1 Runtime Skeleton 设计文档

## 背景

M1 的目标是建立一个最小可运行的 Runtime 骨架，使后续工具审批、workflow 和 UI 都能建立在统一的 session/run/event/state 模型上。

## 目标

- 定义 Session、Run、Event、State 的最小数据模型
- 建立持久化目录和 store 边界
- 打通一次最小 LLM turn 的执行路径
- 为后续恢复能力预留事件与状态结构

## 非目标

- 不做工具调用
- 不做审批弹窗
- 不做文章 workflow
- 不做 UI

## 模块设计

- `registry`：注册 AgentSpec
- `session_manager`：创建、加载、更新 Session
- `run_engine`：驱动单次 Run
- `event_store`：追加写事件日志
- `state_store`：保存 session/run 的当前状态
- `llm/base`：定义最小 provider 接口

## 数据与状态

- `Session`
  - `session_id`
  - `agent_name`
  - `workflow_run_id`
  - `status`
  - `message_count`
- `Run`
  - `run_id`
  - `session_id`
  - `status`
  - `current_step`
  - `last_error`
- `Event`
  - `event_type`
  - `timestamp`
  - `run_id`
  - `payload`

## 输入输出与数据流

1. 接收 agent spec 和输入消息
2. 创建或加载 session
3. 创建 run
4. 调用 provider 生成 assistant 输出
5. 写入 event log
6. 保存 session/run 当前状态

## 错误与恢复

- provider 调用失败时，run 标记为 `FAILED`
- event append 失败时，run 不能标记为完成
- state 与 event 的最小一致性由 append-first 再 update-state 保证
- 重启后可通过 state + event 重新加载 session/run

## Tests that pin behavior

- 创建 session 后，重新加载仍指向同一个 `session_id`
- 同一个 run 完成后，关键事件顺序固定为 `run.created -> run.started -> run.completed`
- session 历史消息可重复读取，不依赖进程内内存
- 不同 session 的消息历史互相隔离
- 重启后从磁盘恢复的 run/session 与重启前语义一致
- 成功的 LLM turn 会记录 `message.added` 并将 assistant 输出持久化到 `run.output_ref`
- 失败路径下 `run.failed` 事件必须先于 `FAILED` 状态落盘（append-first 契约）

## 测试与验收

- 单元测试：
  - session 创建与读取
  - run 创建与状态更新
  - event append
- 集成测试：
  - 创建 session + run + 完成一次最小 turn
- 验收标准：
  - `run.created` / `run.started` / `run.completed` 事件存在
  - session 历史可重载
  - run 状态可重载

## Validator Checklist

- session 与 run 的身份边界是否清晰
- event log 是否足以支持恢复
- state store 与 event store 是否职责分离
- 当前结构是否可扩展到审批与 workflow
