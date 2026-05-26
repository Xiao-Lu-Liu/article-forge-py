# AI Task Ticket

本模板用于给 AI 助手下达单次实现任务。

> 通用约束（如必须先读 SPEC.md / PLAN.md / CLAUDE.md、不要混 Runtime 与 Workflow 语义、改了代码必须同步改文档）已写在 `CLAUDE.md` 中，AI 助手默认遵守，本模板不再重复。

> 如果本次任务会修改生产代码，请先在 `docs/tasks/` 下创建任务工单，并通过 `scripts/check_test_skeleton_gate.py --strict`。

---

## 1. Task Context

**Milestone**

- `M1 | M2 | M3 | M4 | M5`

**Task Title**

- 用一句话说明这次任务要完成什么

**Goal**

- 这次任务完成后，系统新增了什么能力
- 这次任务不负责什么

**Why Now**

- 为什么这个任务应该现在做
- 它和当前里程碑的关系是什么

**Pre-implementation depth**

- [ ] Full checklist（涉及状态机、恢复路径、审批语义、事件顺序）
- [ ] Lite checklist（局部行为改动，只需 Test Plan）
- [ ] Skip（仅限不改变外部可观察行为的改动，如重命名、文案、常量调整）

---

## 2. Scope

**In Scope**

- 本次允许实现的内容
- 本次允许新增或修改的模块
- 本次必须补齐的测试

**Out of Scope**

- 本次不允许顺手做的内容
- 不允许重构的区域
- 不允许改变的语义边界

---

## 3. Pre-Implementation Checklist

> 只有 Task Context 中勾选了 Full / Lite checklist 时才需要填写本节。

### 3.1 Design Constraints

从当前里程碑设计文档中提取与本次任务直接相关的约束：

- 硬约束（必须在代码结构或测试中体现）：
- 实现选择（可权衡，但选定后必须写进 Design notes）：
- 相关 `design_id`：
- 相关 `test_id`：

### 3.2 Test Plan

把验收标准翻译成具体测试：

| 验收标准 | 计划测试名 | 类型 | 验证的可观察行为 |
|---|---|---|---|
| | | unit / integration / e2e | |

同时明确：

- **主路径测试**：本次任务的核心成功链路是什么？哪个测试锁住它？
- **关键失败路径测试**：最重要的异常场景是什么？失败后系统应该表现成什么样？
- **恢复 / 重启语义测试（如有）**：哪些状态需要在重启后可恢复？哪个测试负责 pin 住恢复行为？
- **任务工单同步**：`planned_tests` 是否已经写入 `docs/tasks/<task>.md`，且 stub 已创建？

### 3.3 Docs Sync Preview

完成后必须回看的文档：

- [ ] SPEC.md
- [ ] PLAN.md
- [ ] 当前里程碑设计文档
- [ ] docs/validation/acceptance-validator.md
- [ ] docs/validation/report-template.md
- [ ] 其他：

---

## 4. Implementation Requirements

**Files or modules expected to change**

- `<path or module 1>`
- `<path or module 2>`

**Behavior to add or change**

- 写清楚外部可观察行为，不要只写内部实现

**Must not change**

- 哪些现有行为必须保持不变

**Design notes**

- 如果有关键实现取舍，在这里写死
- 例如恢复策略、命名、目录结构、状态边界

---

## 5. Minimal Example

```md
Milestone: M1
Task Title: 建立 Session 和 Run 的最小持久化模型
Pre-implementation depth: Full checklist

Goal:
- 新增 Session / Run 的最小数据模型与持久化
- 不实现工具调用和审批

In Scope:
- `app/runtime/session_manager.py`
- `app/runtime/state_store.py`
- `app/runtime/event_store.py`
- 对应集成测试

Out of Scope:
- workflow
- approval
- UI

Design Constraints:
- 硬约束：event append 必须先于 state save（append-first 恢复契约）
- 硬约束：session 历史消息必须持久化，不依赖进程内内存

Test Plan:
| 验收标准 | 计划测试名 | 类型 | 验证行为 |
|---|---|---|---|
| session 可重载 | test_session_survives_store_reinstantiation | integration | 重启后同一 session_id 指向同一 session |
| 事件顺序固定 | test_run_events_ordered_created_started_completed | integration | run.created -> run.started -> run.completed |
| 消息历史可重读 | test_messages_survive_reload | integration | session message history 持久化与重载 |
| 主路径 | test_successful_turn_with_fake_provider | integration | provider 返回 assistant_message 后正确持久化 |

Implementation:
- 可以创建 session 和 run
- 可以从磁盘读取已保存状态

Docs Sync:
- [x] 当前里程碑设计文档（Tests that pin behavior 需更新）
```
