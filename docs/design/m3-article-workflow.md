# M3 Article Workflow MVP 设计文档

> 状态：ready for implementation after validator review

## 背景

M3 将文章工作流作为首个内置 workflow 接入 Runtime，用于验证底层能力足够支撑真实业务流程，而不回退成硬编码脚本。

M3 的关键不是“把文章流程跑通一次”，而是证明：

- workflow 建立在 runtime 之上，而不是绕开 runtime 直接写脚本
- workflow checkpoint 与 runtime checkpoint 是两类不同的等待机制
- stage / round / artifact handoff 可以恢复、追溯、独立验收

## 目标

- 定义 `ArticleWorkflowRun`、`WorkflowStatus`、`WorkflowCheckpoint`
- 定义 article stage、round、artifact contract
- 定义 workflow 到 runtime 的 linkage 模型
- 接入 orchestrator 与文章 agents
- 支持 workflow checkpoint 与 review retry

## 非目标

- 不做 story workflow
- 不做完整 UI
- 不做多 workflow 通用配置加载
- 不做 publish 平台集成
- 不做 agent 间共享内存式上下文传递

## 模块设计

- [design_id: M3-D001] `models`：`ArticleWorkflowRun`、`WorkflowStatus`、`WorkflowCheckpoint`、artifact metadata
- [design_id: M3-D002] `stages`：article stage 枚举、合法迁移规则、round 推进规则
- [design_id: M3-D003] `orchestrator`：只根据 workflow state 与显式 artifacts 决定下一步 agent / checkpoint / transition
- [design_id: M3-D004] `agents/*`：intent/research/planner/writer/reviewer/fact-checker 的 runtime-facing wrappers
- [design_id: M3-D005] `article_store`：只负责 article artifacts 的命名、读写、列举与校验，不负责 runtime state/event 持久化

## 数据与状态

- [design_id: M3-D006] `WorkflowStatus`
  - `QUEUED`
  - `RUNNING`
  - `WAITING_CHECKPOINT`
  - `BLOCKED`
  - `COMPLETED`
  - `FAILED`
- [design_id: M3-D007] `WorkflowCheckpoint`
  - `checkpoint_id`
  - `workflow_run_id`
  - `stage`
  - `round`
  - `reason`
  - `prompt`
  - `status`
  - `resolution`
  - `created_at`
  - `resolved_at`
- [design_id: M3-D008] `ArticleWorkflowRun`
  - `workflow_run_id`
  - `slug`
  - `status`
  - `stage`
  - `round`
  - `current_agent`
  - `latest_run_id`
  - `active_checkpoint_id`
  - `artifact_index`
  - `session_index`
  - `run_history`
  - `created_at`
  - `updated_at`

### Runtime Linkage

- [design_id: M3-D009] `session_index` 必须显式记录 `agent_name -> session_id`，用于保证 agent session 隔离可追踪
- [design_id: M3-D010] `run_history` 必须追加记录每次 workflow step 对应的 `stage / round / agent / run_id / session_id / produced_artifacts`
- [design_id: M3-D011] `latest_run_id` 只是便利字段，不能替代完整的 `run_history`

### Artifact Contract

- [design_id: M3-D012] `intent.md`
- [design_id: M3-D013] `research.md`
- [design_id: M3-D014] `brief.md`
- [design_id: M3-D015] `plan-v{round}.md`
- [design_id: M3-D016] `draft-v{round}.md`
- [design_id: M3-D017] `review-v{round}.md`
- [design_id: M3-D018] `fact-check-v{round}.md`
- [design_id: M3-D019] `final.md`

规则：

- [design_id: M3-D020] `brief.md` 在 M3 中是跨 round 稳定 artifact；review fail 后复用已有 brief
- [design_id: M3-D021] `plan / draft / review / fact-check` 必须按 round versioned，禁止覆盖上一轮证据
- [design_id: M3-D022] `final.md` 只允许从通过 fact-check 的当前 round draft 产出
- [design_id: M3-D023] `article_store` 只管理业务 artifact；runtime 的 `event/state/approval/session/run` 仍由 runtime store 负责

## Stage Model

- [design_id: M3-D024] `ArticleStage`
  - `IDEA_RECEIVED`
  - `INTENT_READY`
  - `RESEARCH_READY`
  - `BRIEF_READY`
  - `PLAN_READY`
  - `DRAFT_READY`
  - `REVIEW_READY`
  - `FACT_CHECK_READY`
  - `FINAL_READY`

### Allowed Transitions

- [design_id: M3-D025] `IDEA_RECEIVED -> INTENT_READY`
- [design_id: M3-D026] `INTENT_READY -> RESEARCH_READY`
- [design_id: M3-D027] `RESEARCH_READY -> BRIEF_READY`
- [design_id: M3-D028] `BRIEF_READY -> PLAN_READY`
- [design_id: M3-D029] `PLAN_READY -> DRAFT_READY`
- [design_id: M3-D030] `DRAFT_READY -> REVIEW_READY`
- [design_id: M3-D031] `REVIEW_READY -> FACT_CHECK_READY` only when review passes
- [design_id: M3-D032] `REVIEW_READY -> PLAN_READY` when review fails; must increment `round`
- [design_id: M3-D033] `FACT_CHECK_READY -> FINAL_READY` only when no blocking findings remain

### Round Rules

- [design_id: M3-D034] workflow starts at `round = 1`
- [design_id: M3-D035] only review failure may auto-increment `round` in M3
- [design_id: M3-D036] when `round` increments, the workflow re-enters `PLAN_READY`; it must not skip directly to `DRAFT_READY`

### WorkflowStatus Transition Table

| Current status | Trigger | Next status | Side effects | Recovery semantics |
|---|---|---|---|---|
| `QUEUED` | workflow run created and accepted by orchestrator | `RUNNING` | initialize first step selection | restart-safe from persisted workflow record |
| `RUNNING` | agent step completes and more work remains | `RUNNING` | append `run_history`, update `artifact_index`, advance `stage` when allowed | continue from latest persisted workflow state |
| `RUNNING` | business decision required | `WAITING_CHECKPOINT` | create `WorkflowCheckpoint`, set `active_checkpoint_id` | resume through checkpoint resolution, not runtime approval |
| `RUNNING` | artifact validation fails but can be investigated | `BLOCKED` | record failure reason and source `run_id/session_id` | human/operator may inspect and repair inputs |
| `RUNNING` | unrecoverable workflow error | `FAILED` | record terminal workflow error | terminal unless explicitly retried by future milestone logic |
| `WAITING_CHECKPOINT` | checkpoint resolved | `RUNNING` | write checkpoint resolution, clear `active_checkpoint_id`, continue same `workflow_run_id` | resumes from persisted checkpoint + workflow state |
| `WAITING_CHECKPOINT` | checkpoint rejected or abandoned with no valid next path | `BLOCKED` | preserve checkpoint and reason for audit | requires explicit human intervention |
| `BLOCKED` | operator fixes artifacts/state and restarts workflow | `RUNNING` | append recovery event, re-enter orchestrator loop | resumes from repaired persisted state |
| `RUNNING` | final artifact accepted | `COMPLETED` | write `final.md`, mark workflow terminal | terminal, replayable from persisted evidence |

### ArticleStage Transition Table

| Current stage | Trigger / required input | Next stage | Produced artifact | Round effect |
|---|---|---|---|---|
| `IDEA_RECEIVED` | intent agent completes successfully | `INTENT_READY` | `intent.md` | none |
| `INTENT_READY` | research agent completes successfully | `RESEARCH_READY` | `research.md` | none |
| `RESEARCH_READY` | planner creates stable brief | `BRIEF_READY` | `brief.md` | none |
| `BRIEF_READY` | planner creates round-specific plan | `PLAN_READY` | `plan-v{round}.md` | none |
| `PLAN_READY` | writer produces draft | `DRAFT_READY` | `draft-v{round}.md` | none |
| `DRAFT_READY` | reviewer produces review | `REVIEW_READY` | `review-v{round}.md` | none |
| `REVIEW_READY` | review passes | `FACT_CHECK_READY` | none | none |
| `REVIEW_READY` | review fails | `PLAN_READY` | none | `round += 1` |
| `FACT_CHECK_READY` | fact-check passes with no blocking findings | `FINAL_READY` | `fact-check-v{round}.md`, then `final.md` | none |
| `FACT_CHECK_READY` | fact-check reports blocking findings | `BLOCKED` | `fact-check-v{round}.md` | none |

### Checkpoint Transition Table

| Current checkpoint status | Trigger | Next checkpoint status | Workflow effect |
|---|---|---|---|
| `PENDING` | human provides resolution | `RESOLVED` | workflow may return to `RUNNING` |
| `PENDING` | human explicitly declines available choices | `REJECTED` | workflow enters `BLOCKED` unless a fallback path is defined |
| `PENDING` | workflow is cancelled or superseded | `CANCELLED` | workflow remains blocked or failed based on caller decision |

### State Diagram

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> RUNNING: orchestrator starts
    RUNNING --> RUNNING: successful step + more work
    RUNNING --> WAITING_CHECKPOINT: business decision required
    WAITING_CHECKPOINT --> RUNNING: checkpoint resolved
    WAITING_CHECKPOINT --> BLOCKED: rejected / abandoned
    RUNNING --> BLOCKED: artifact validation failure
    RUNNING --> FAILED: unrecoverable workflow error
    RUNNING --> COMPLETED: final artifact accepted
    BLOCKED --> RUNNING: operator repair + restart
```

## 输入输出与数据流

1. 接收初始 idea
2. 创建 `ArticleWorkflowRun`
3. 初始化 `round = 1`、`stage = IDEA_RECEIVED`
4. orchestrator 根据当前 `stage + round + artifacts + workflow status` 选择下一步 agent
5. orchestrator 为该 agent 绑定独立 session，或复用该 agent 既有 session
6. agent 只读取显式 artifacts 和 workflow state，不读取其他 agent 的隐式 session memory
7. runtime 执行 agent run，并写回 runtime event/state/session/run 证据
8. workflow 层根据产出的 artifacts 和结构化结果推进 stage
9. 如遇 workflow checkpoint，创建 `WorkflowCheckpoint`，workflow 进入 `WAITING_CHECKPOINT`
10. 人工决策写回 checkpoint resolution 后，workflow 使用同一 `workflow_run_id` 恢复推进

## Checkpoint Boundary

- [design_id: M3-D037] runtime checkpoint 只表示工具/权限/运行时级等待，例如 `WAITING_APPROVAL`、`WAITING_HUMAN`
- [design_id: M3-D038] workflow checkpoint 只表示业务流程级等待，例如“是否接受这个方向”或“review 后是否进入下一轮”
- [design_id: M3-D039] workflow checkpoint 不能复用 `ApprovalRequest`
- [design_id: M3-D040] workflow checkpoint 恢复不能通过 runtime approval 流完成，而必须通过 `WorkflowCheckpoint` resolution 完成
- [design_id: M3-D041] workflow 处于 `WAITING_CHECKPOINT` 时，底层 runtime run 应已进入 terminal 或 stable waiting state；不能存在语义不清的“双重推进者”

## Orchestrator Contract

- [design_id: M3-D042] orchestrator 的输入只能是：`ArticleWorkflowRun`、显式 artifact 列表、checkpoint resolution、结构化 review/fact-check 结果
- [design_id: M3-D043] orchestrator 不能直接读取其他 agent 的完整 session transcript 作为业务依赖
- [design_id: M3-D044] orchestrator 不能在 runtime 层实现文章阶段逻辑；阶段规则必须留在 workflow layer
- [design_id: M3-D045] orchestrator 的输出必须是结构化决策：`next_agent | next_stage | checkpoint | failure`

## 错误与恢复

- [design_id: M3-D046] artifact 校验失败时，workflow 进入 `BLOCKED`
- [design_id: M3-D047] review fail 时，`round += 1` 并回到 `PLAN_READY`
- [design_id: M3-D048] fact check 存在未解决阻塞项时，workflow 不允许进入 `FINAL_READY`
- [design_id: M3-D049] 应用重启后，workflow 必须能根据 `ArticleWorkflowRun + artifact_index + runtime stores` 继续恢复
- [design_id: M3-D050] 若某个 runtime run 失败，workflow 必须记录失败来源的 `run_id / session_id / stage / round`

## Tests that pin behavior

- [test_id: M3-T001] `test_workflow_checkpoint_is_distinct_from_runtime_checkpoint`：workflow checkpoint 与 runtime checkpoint 必须是两类不同状态与对象
- [test_id: M3-T002] `test_review_fail_returns_to_next_round_plan`：review fail 后必须回到下一轮 `PLAN_READY`，并增加 `round`
- [test_id: M3-T003] `test_fact_check_blockers_prevent_final_ready`：fact check 存在阻塞项时，workflow 不能进入 `FINAL_READY`
- [test_id: M3-T004] `test_orchestrator_uses_only_explicit_artifacts_and_workflow_state`：orchestrator 只依赖显式 artifact 和 workflow state，不依赖隐式共享上下文
- [test_id: M3-T005] `test_workflow_run_persists_runtime_linkage_per_step`：每个 workflow step 都能追溯到对应 `run_id / session_id / produced_artifacts`
- [test_id: M3-T006] `test_workflow_recovers_after_restart_from_persisted_state`：重启后 workflow 可从持久化 state + artifacts 恢复
- [test_id: M3-T007] `test_round_versioned_artifacts_do_not_overwrite_previous_round`：review fail 后下一轮 artifacts 不能覆盖上一轮证据
- [test_id: M3-T008] `test_workflow_checkpoint_resume_keeps_same_workflow_run_id`：workflow checkpoint 恢复时继续使用同一 `workflow_run_id`

## 测试与验收

- 单元测试：
  - stage transition table
  - round increment rules
  - article artifact naming / validation
  - orchestrator structured decision contract
- 集成测试：
  - 从 idea 到 `INTENT_READY`
  - 从 idea 到 `DRAFT_READY`
  - review fail 后进入下一轮 `PLAN_READY`
  - workflow checkpoint 创建与恢复
  - runtime failure 映射到 workflow failure / blocked state
- e2e：
  - 一条最小文章链路
  - 一条带 review fail retry 的文章链路
- 验收标准：
  - workflow checkpoint 与 runtime checkpoint 分离
  - stage / round 推进符合设计状态机
  - workflow 能追溯到每一步对应的 runtime run/session
  - artifacts handoff 只通过显式文件与 workflow state 完成
  - 重启后 workflow 可恢复

## Validator Checklist

- workflow 是否真正建立在 runtime 之上，而不是直接写顺序脚本
- orchestrator 是否只消费显式产物
- `ArticleWorkflowRun` 是否保存了足够的 runtime linkage
- stage/round 推进是否符合状态机，而不是散落在 `if/else`
- workflow checkpoint 是否没有混入 runtime 审批语义
- artifact versioning 是否足以支持 review retry 与审计
- 恢复路径是否能从持久化 state + runtime evidence 验证
