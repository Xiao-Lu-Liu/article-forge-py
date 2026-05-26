# Article Forge Python Runtime 实施计划

> 当前版本：v0.2.0-draft
> 对应规格：`SPEC.md v0.2.0-draft`
> 目标：将 `article-forge-py` 按“Runtime Core 优先，Article Workflow 其次”的顺序落地，并通过独立 validator 做阻断验收

---

## 一、计划目标

这份计划不重复 `SPEC.md` 的架构说明，重点回答：

1. 先做什么
2. 每个阶段交付什么
3. 做到什么程度算完成
4. 每个阶段由谁、按什么标准独立验收

本计划默认按单用户、本地运行、MVP 优先的方式推进。

---

## 二、实施原则

- 先打通最小运行链路，再扩能力
- 先保证可恢复和可审计，再追求 agent 数量
- 先做通用 Runtime，再做文章工作流细节
- CLI 和 UI 都只能调用同一套 Runtime/Workflow service
- 每个里程碑结束时都要有可演示结果
- 每个里程碑必须同时通过程序化验收和独立 validator 验收
- 每个里程碑开始前必须先完成对应设计文档

### 2.1 参考源码原则

`article-forge-py` 不要求复刻 Claude Code 的实现，但在设计以下能力时，应显式参考 `claude-code-main` 的对应代码入口：

- session / remote session 管理
- 权限请求与权限响应桥接
- 文件写入审批交互
- 通用权限弹窗与反馈输入

参考方式是“借鉴机制与边界”，不是照搬 TypeScript 结构到 Python。

### 2.2 独立验收原则

新增固定独立角色：`Acceptance Validator`。

职责：

- 不参与实现
- 不修改代码
- 只读取 `SPEC.md`、`PLAN.md`、当前里程碑设计文档、测试结果和关键运行样本
- 对照里程碑验收标准和指定的 Claude Code 参考文件做独立判断
- 既验证“功能是否完成”，也验证“验收标准是否准确、充分、没有漏项”

固定输入：

- `SPEC.md`
- `PLAN.md`
- 当前里程碑设计文档
- 当前里程碑验收条目
- 测试结果
- 关键 `session / run / approval / event log` 样本
- 必要时对照下列参考文件：
  - `/Users/liuxiaolu/Downloads/claude-code-main/src/remote/RemoteSessionManager.ts`
  - `/Users/liuxiaolu/Downloads/claude-code-main/src/remote/remotePermissionBridge.ts`
  - `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/PermissionPrompt.tsx`
  - `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/FilePermissionDialog/FilePermissionDialog.tsx`
  - `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/FilePermissionDialog/useFilePermissionDialog.ts`
  - `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/SandboxPermissionRequest.tsx`

固定输出：

- `pass`
- `fail`
- `blockers`
- `spec deviations`
- `acceptance gaps`
- `reference mismatches`

规则：

- 每个里程碑的完成必须同时满足：
  - `Implementation Acceptance` 通过
  - `Independent Validation Gate` 获得 `pass`
- 如果 validator 输出 `fail`，该里程碑不能视为完成
- 如果 validator 发现验收标准过弱或漏项，必须先修订验收标准，再重新验收

### 2.3 设计门原则

每个里程碑开始前都需要设计说明，但采用分级设计策略：

- `M1 / M2 / M3`：正式详细设计文档
- `M4 / M5`：轻量实施设计说明 + 验收清单

详细设计文档至少包含：

- 标题
- 背景
- 目标
- 非目标
- 模块设计
- 数据与状态
- 输入输出与数据流
- 错误与恢复
- Tests that pin behavior
- 测试与验收
- validator checklist

轻量设计文档至少包含：

- 标题
- 本阶段改动点
- 实现边界
- 验收清单
- validator checklist

---

## 三、里程碑总览

| 里程碑 | 名称 | 目标 | 设计文档 | 验收门 |
|------|------|------|------|------|
| M1 | Runtime Skeleton | 建立 Session / Run / Event / Store 骨架 | `docs/design/m1-runtime-skeleton.md` | 程序化验收 + validator |
| M2 | Tooling + Approval | 打通工具调用、权限审批、恢复执行 | `docs/design/m2-tooling-approval.md` | 程序化验收 + validator |
| M3 | Article Workflow MVP | 跑通一篇文章从 intent 到 final 的核心链路 | `docs/design/m3-article-workflow.md` | 程序化验收 + validator |
| M4 | UX Surface | 提供 CLI + Streamlit 的可操作界面 | `docs/design/m4-ux-surface.md` | 程序化验收 + validator |
| M5 | Stabilization | 补测试、修恢复路径、准备扩展 story workflow | `docs/design/m5-stabilization.md` | 程序化验收 + validator |

---

## 四、M1：Runtime Skeleton

### 4.1 目标

建立最小可运行 Runtime，使系统能创建 session、启动 run、记录事件、保存状态。

### 4.1.1 参考 Claude Code 源码

- `/Users/liuxiaolu/Downloads/claude-code-main/src/remote/RemoteSessionManager.ts`
- `/Users/liuxiaolu/Downloads/claude-code-main/src/remote/remotePermissionBridge.ts`

关注点：

- session 生命周期如何抽象
- 消息流与控制流如何区分
- permission request 如何与普通消息分离处理

### 4.2 交付物

- `app/runtime/registry.py`
- `app/runtime/session_manager.py`
- `app/runtime/run_engine.py`
- `app/runtime/event_store.py`
- `app/runtime/state_store.py`
- `app/llm/base.py`
- Runtime 基础数据模型
- 本地目录初始化逻辑

### 4.3 功能范围

- 注册一个 AgentSpec
- 创建 Session
- 创建 Run
- 写入 `session.json`、`run.json`、`events.jsonl`
- 执行一次最小 LLM turn
- 保存 assistant 文本输出

### 4.4 完成定义

#### Design Ready

- `docs/design/m1-runtime-skeleton.md` 已完成
- session / run / event / state 的模型边界已明确
- 恢复路径和非目标已写清楚

#### Implementation Acceptance

- 可以通过代码接口创建一个 session 和一个 run
- run 启动后会写入事件：`run.created`、`run.started`、`run.completed`
- 同一个 session 的历史消息可以被再次读取
- 重启应用后仍能从磁盘读取 session/run 状态

#### Independent Validation Gate

validator 至少确认：

- session 与 run 的身份边界清晰
- event log 足以支撑恢复
- 当前实现是“可恢复骨架”，而不是一次性脚本

### 4.5 不做的内容

- 工具调用
- 审批弹窗
- 文章工作流
- Streamlit 页面

---

## 五、M2：Tooling + Approval

### 5.1 目标

补齐 Claude Code 风格 Runtime 的关键能力：工具路由、权限审批、审批后恢复执行。

### 5.1.1 参考 Claude Code 源码

- `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/SandboxPermissionRequest.tsx`
- `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/PermissionPrompt.tsx`
- `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/FilePermissionDialog/FilePermissionDialog.tsx`
- `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/FilePermissionDialog/useFilePermissionDialog.ts`

关注点：

- 审批选项如何设计为 `允许一次 / 持久允许 / 拒绝`
- 拒绝后如何把“告诉 agent 如何调整”的反馈带回执行链路
- 文件权限审批与一般权限审批如何分层
- 权限 UI 和权限处理逻辑如何解耦

### 5.2 交付物

- `app/runtime/tool_router.py`
- `app/runtime/approval_service.py`
- `app/runtime/workspace_manager.py`
- `app/tools/fs_read.py`
- `app/tools/fs_write.py`
- `app/tools/human_input.py`
- `app/tools/web_search.py` 的接口骨架
- Approval 持久化模型

### 5.3 功能范围

- Agent 可声明允许使用的工具
- Runtime 能识别模型返回的 tool call
- `fs_read` 可读取白名单路径
- `fs_write` 在写入前触发审批
- 审批通过后自动恢复 run
- 审批拒绝后 run 进入 `WAITING_HUMAN` 或 `FAILED`

### 5.4 完成定义

#### Design Ready

- `docs/design/m2-tooling-approval.md` 已完成
- 工具调用路由、审批模型、恢复策略已明确
- `always allow` 的作用域在设计文档中固定

#### Implementation Acceptance

- 一个测试 agent 可以读取输入文件并请求写回输出
- 写文件前一定产生 `approval.requested`
- 用户批准一次后，run 自动继续并完成写入
- 用户拒绝后，run 不会继续执行后续步骤
- 同一个 workflow run 的审批记录能被单独查询

#### Independent Validation Gate

validator 至少确认：

- 审批真的阻断执行，不是日志级提示
- 批准后恢复路径完整
- 权限 UI 与权限处理逻辑是分层的
- 文件权限和通用权限的边界合理

### 5.5 风险点

- “始终允许”的作用域需要尽早固定
- `web_search` 在 MVP 阶段是 mock、provider 内置搜索还是外部接口，需要尽快拍板

---

## 六、M3：Article Workflow MVP

### 6.1 目标

把现有写作流程真正挂到 Runtime 上，形成首个内置 workflow。

### 6.1.1 参考 Claude Code 源码

- `/Users/liuxiaolu/Downloads/claude-code-main/src/remote/RemoteSessionManager.ts`
- `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/PermissionPrompt.tsx`

关注点：

- workflow 层如何消费 runtime 层的等待态
- 用户反馈如何不破坏 session 隔离
- orchestrator 如何只消费显式产物，而不是隐式共享上下文

### 6.2 交付物

- `app/workflows/article/models.py`
- `app/workflows/article/stages.py`
- `app/workflows/article/orchestrator.py`
- `app/workflows/article/agents/*`
- `app/storage/article_store.py`
- `templates/` 的文章模板接入

### 6.3 功能范围

- 创建 article workflow run
- 维护文章 stage 与 round
- 通过 orchestrator 决定下一步 agent
- 生成并保存：
  - `intent.md`
  - `research.md`
  - `brief.md`
  - `plan-vN.md`
  - `draft-vN.md`
  - `review-vN.md`
  - `fact-check.md`
  - `final.md`
- 支持 review fail 后进入下一轮
- 支持 workflow checkpoint

### 6.4 完成定义

#### Design Ready

- `docs/design/m3-article-workflow.md` 已完成
- workflow state、artifact contract、checkpoint 模型已明确
- workflow checkpoint 与 runtime checkpoint 的边界已写清楚

#### Implementation Acceptance

- 能从一个初始 idea 创建文章 workflow
- 能推进到 `INTENT_READY`
- 能推进到 `DRAFT_READY`
- review fail 后 round 自动加 1，并重新生成 plan
- fact check 检出阻塞项时，workflow 不允许直接 publish

#### Independent Validation Gate

validator 至少确认：

- workflow 真正建立在 runtime 之上
- workflow checkpoint 与 runtime checkpoint 明确分离
- round/stage 推进符合 `SPEC.md`

### 6.5 决策点

- Writer 是否独立 session
- Brief 与 Plan 是否由同一个 planner run 产出
- Article artifact 命名是否为将来多 workflow 留接口

---

## 七、M4：UX Surface

### 7.1 目标

让用户可以不用直接写 Python 代码就完成创建、审批、推进、查看运行状态。

### 7.1.1 参考 Claude Code 源码

- `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/PermissionPrompt.tsx`
- `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/FilePermissionDialog/FilePermissionDialog.tsx`
- `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/SandboxPermissionRequest.tsx`

关注点：

- 权限弹窗的信息密度
- 是否展示具体文件路径 / host / 风险提示
- 批准与拒绝操作的键盘友好性
- “批准但给反馈”这种高级交互是否保留到第二阶段

### 7.2 交付物

- CLI 入口
- Streamlit Dashboard
- Workflow Detail 页面
- Run Detail 页面
- Workflow Detail 内嵌审批处理
- Settings 页面

### 7.3 CLI 范围

```bash
afpy workflow create <slug>
afpy workflow status <slug>
afpy workflow next <slug>
afpy run inspect <run_id>
afpy approval list
afpy approval approve <approval_id> --once
afpy approval deny <approval_id>
```

### 7.4 UI 范围

- 查看所有 workflow
- 查看文章当前阶段
- 查看待审批项
- 执行批准/拒绝
- 查看最新 run 事件时间线
- 查看主要产物内容

### 7.5 完成定义

#### Design Ready

- `docs/design/m4-ux-surface.md` 已完成
- CLI 和 UI 的职责边界明确
- UI 不持有独立业务逻辑的约束已明确

#### Implementation Acceptance

- 用户可在 UI 创建一篇文章
- 用户可在 UI 处理审批请求
- 用户可在 UI 看到 run 被阻塞的原因
- CLI 与 UI 对同一 workflow 的展示状态一致

#### Independent Validation Gate

validator 至少确认：

- CLI 与 UI 共享同一 Runtime API
- 没有双份业务逻辑
- 权限交互展示了关键上下文和风险信息

---

## 八、M5：Stabilization

### 8.1 目标

在正式扩展第二个 workflow 前，把 Runtime 的恢复性、可测试性和边界条件补稳。

### 8.2 交付物

- 完整的 integration 测试
- 最小 e2e 测试
- 恢复与重试相关修复
- 文档补充
- 后续 `story workflow` 的扩展建议

### 8.3 功能范围

- 中断后恢复 run
- 损坏状态文件的报错与修复指引
- 审批记录查询
- workflow 卡住时的人工接管流程

### 8.4 完成定义

#### Design Ready

- `docs/design/m5-stabilization.md` 已完成
- 恢复、回放、人工接管的边界明确
- 扩展 story workflow 的约束已整理

#### Implementation Acceptance

- 重启应用后，待审批 run 仍可继续
- 历史 run 可回放关键事件
- 至少有一条完整文章链路的 e2e 用例
- 已整理出 Runtime 与 Article Workflow 的扩展边界

#### Independent Validation Gate

validator 至少确认：

- 重启后恢复真实可用
- 历史回放与人工接管可验证
- 当前边界足够支撑未来 story workflow

---

## 九、任务拆分建议

### 9.1 第一批实现顺序

1. 基础配置与目录初始化
2. Runtime 数据模型
3. State Store / Event Store
4. 最小 LLM Provider
5. Run Engine 单轮执行

### 9.2 第二批实现顺序

1. Tool Router
2. `fs_read`
3. `fs_write`
4. Approval Service
5. 恢复执行

### 9.3 第三批实现顺序

1. Article Store
2. Article stages
3. Orchestrator
4. Intent / Research / Planner
5. Writer / Reviewer / Fact Checker

### 9.4 第四批实现顺序

1. CLI
2. Dashboard
3. Run Detail
4. Workflow Detail

---

## 十、关键决策清单

这些问题最好在 M2 结束前确认，否则后面容易返工：

### 10.1 Runtime 相关

- `web_search` 的真实实现是什么
- 审批“始终允许”的粒度是 `tool`、`path`、`workflow` 还是 `session`
- run 恢复是原地继续，还是创建新的 resumed run
- Session / Run / Approval 三者的 id 关系是否完全独立

### 10.2 Workflow 相关

- Writer 是否必须独立 session
- 是否保留人工编辑 `draft.md` 的入口
- review fail 的最大轮数是否固定为 3

### 10.3 扩展相关

- 底层目录是否从一开始就避免过度写死 `article`
- 后续 `story workflow` 是内置 Python 实现，还是可配置 workflow spec

---

## 十一、公共流程约束

计划中新增两类非业务接口约束：

- `Milestone Design Doc`
  - 每个里程碑开始前必须存在对应设计文档，并作为实现输入
- `Validation Report`
  - 每个里程碑结束后必须存在结构化验收报告，并作为能否进入下一个里程碑的 gate

建议最小输出结构：

### 11.1 设计文档

- 标题
- 背景
- 目标
- 非目标
- 模块设计
- 数据与状态
- 错误与恢复
- Tests that pin behavior
- 测试与验收
- validator checklist

### 11.2 验收报告

- milestone
- verdict
- blockers
- unmet acceptance criteria
- spec deviations
- reference mismatches
- next actions

---

## 十二、测试与验收机制

每个里程碑都必须有两层验收：

### 12.1 程序化验收

- 单元测试
- 集成测试
- e2e 或最小行为验证
- 关键状态与产物检查

### 12.2 独立 validator 验收

- 对照 `SPEC.md`
- 对照当前里程碑设计文档
- 对照当前 `PLAN.md`
- 对照必要的 Claude Code 参考文件

### 12.3 集成测试编写时机

集成测试不要等到最后补，也不要在接口尚未稳定前一次写太多。

推荐节奏：

- `M1` 结束时开始写第一批最小 Runtime 集成测试
  - 目标：pin 住 session / run / event / state 的主链路行为
- `M2` 实现过程中同步扩展 approval / resume 集成测试
  - 目标：在工具调用、审批阻断、审批恢复三者开始协同时立即锁行为
- `M3` 实现过程中同步补齐 article workflow 集成测试
  - 目标：在 stage、round、checkpoint 开始协同时立即锁行为
- `M4 / M5` 不应再承担“首次建立核心集成测试”的职责
  - 重点转为 CLI / UI 一致性、恢复性和稳定性验证

具体规则：

- 单元测试：模块一成型就写
- 集成测试：两个以上模块开始协同时就写
- e2e：最小主链路跑通后再写

最低要求：

- `M1` 至少有 1 到 2 个 Runtime 最小集成测试
- `M2` 集成测试成为 approval / resume 验收主力
- `M3` 集成测试覆盖 article workflow 主链路和失败回路

validator 至少覆盖这些场景：

- `M1`
  - session 与 run 的身份边界是否清晰
  - event log 是否足以支持恢复
- `M2`
  - 写文件是否必经审批
  - 拒绝审批后是否不会继续执行
  - 批准后是否能正确恢复
- `M3`
  - workflow checkpoint 和 runtime checkpoint 是否明确分离
  - round/stage 推进是否符合 spec
- `M4`
  - CLI 和 UI 是否共享同一实现入口
- `M5`
  - 重启后恢复、历史回放、人工接管是否可验证

---

## 十三、完成定义

项目达到“MVP 可用”时，至少满足以下条件：

- 有可运行的 Runtime Core
- 有独立 Session 与 Run
- 有至少 2 个真实工具能力
- 有审批和恢复机制
- Article Workflow 可从 idea 推进到 final
- CLI 与 UI 都能驱动同一套流程
- 有基础集成测试覆盖核心链路
- 每个已完成里程碑都附带 validator 的 `pass` 验收报告

---

## 十四、建议的下一步

按当前状态，最合适的下一步是直接开始 M1，但必须先以 `docs/design/m1-runtime-skeleton.md` 为输入完成实现。

实施顺序：

1. 完成 M1 设计文档
2. 建立 Runtime 数据模型
3. 建立 state/event store
4. 建立最小 run engine
5. 输出首份 validator 验收报告

完成这条链路后，整个项目就会从“规格阶段”真正进入“可执行骨架阶段”。

---

## 附录：当前建议优先阅读的 Claude Code 文件

如果只读最少量源码，优先顺序建议如下：

1. `/Users/liuxiaolu/Downloads/claude-code-main/src/remote/RemoteSessionManager.ts`
   理解 session、消息、permission request 的基本分工。
2. `/Users/liuxiaolu/Downloads/claude-code-main/src/remote/remotePermissionBridge.ts`
   理解远端权限请求如何被本地 UI 消费。
3. `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/PermissionPrompt.tsx`
   理解通用权限 prompt 的交互设计。
4. `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/FilePermissionDialog/FilePermissionDialog.tsx`
   理解文件写入审批的展示重点。
5. `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/FilePermissionDialog/useFilePermissionDialog.ts`
   理解权限选项、反馈输入和处理逻辑的拆分方式。
6. `/Users/liuxiaolu/Downloads/claude-code-main/src/components/permissions/SandboxPermissionRequest.tsx`
   理解网络权限审批的最小交互模型。
