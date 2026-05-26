# Article Forge Python Runtime

本文件定义 `article-forge-py` 的仓库级工作规范，适用于：

- 人类开发者
- AI coding agents（如 Claude、Codex）
- 任何会修改代码、文档、设计文档或测试的自动化流程

目标很简单：让 Runtime、Workflow、Docs 和 Tests 长期保持一致，不靠“事后补文档”。

如果本次任务由 AI coding agent 执行，优先使用：

- `docs/templates/ai-task-template.md`

---

## 1. General Rules

- 先读 `SPEC.md`、`PLAN.md` 和 `implementation-notes.md`，再做结构性改动。
- 不要绕过里程碑设计文档直接实现高风险模块。
- 优先做小而清晰的模块，不要把新逻辑继续堆到中心文件里。
- 改动行为时，必须同步更新文档和测试，不接受“代码先改，文档以后补”。
- 当设计、实现和文档冲突时，不要静默选择其一；先统一它们。

### 1.1 Engineering Invariants

- 状态机字段优先于文案判断。任何 workflow/run 推进逻辑必须读取结构化状态、结构化字段或显式 artifact 解析结果，不要依赖自然语言文案、按钮文字或模型叙述来决定状态流转。
- 结构化 function call 优先于文本约定。只要模型输出会改变系统行为、工具参数、审批内容或持久化 artifact，就必须走结构化协议或 function call，并做 schema 校验；不要靠关键词、固定段落标题或自然语言猜测意图。
- 每次线上故障或用户可见回归都要补一条集成测试。测试应复现真实链路，例如 `Ask Agent -> update_pending_tool_call -> Approve Once -> fs_write 落盘`，而不只验证孤立 helper。
- 共享业务语义必须有单一事实来源。凡是会同时影响 orchestrator、service、UI、测试的枚举/原因/路径/动作，不允许在多层手写多份 map；应抽为 registry、policy 或 helper，例如 `artifact_paths.py`、`checkpoint_policy.py`。
- UI 不拥有状态机语义。UI 只能展示 service 层提供的 workflow snapshot、next action、label/options 和用户可执行命令；不能在 UI 层重新实现 `stage -> agent`、round/stage 转换、artifact 目标、checkpoint reason、retry budget 或 plan/review/fact-check 分支判断。若 UI 需要知道“下一步是谁/该做什么”，必须调用 `WorkflowService.get_next_action()` 或等价 service API，而不是根据 `workflow.stage`、`current_agent`、文件是否存在或按钮文案自行推导。
- 自动重试上限不是终态失败。对可修复的 plan/review/fact-check 问题，到达上限后应转为人工 checkpoint；只有用户拒绝、硬约束违规、缺少不可恢复 artifact 或基线需要人工确认时，才进入 terminal block/fail。
- 模型不负责生成系统约束。用于约束后续流程的 contract/fix-contract/path policy 等应由系统从结构化来源确定性生成或校验；模型负责内容生成和映射执行，不负责维护状态机不变量。
- Evaluator agent 默认显式上下文和会话隔离。`contract_validator`、`reviewer`、`fact_checker` 等评估角色必须读取当前 round 的 artifact 和 contract 上下文，不应依赖历史 session 记忆，也不能被原始 `user_input` 覆盖 workflow 构造的 run input。

---

## 2. Naming Conventions

### 2.1 Python 代码

- 模块文件使用 `snake_case.py`
- 类名使用 `PascalCase`
- 函数、方法、变量使用 `snake_case`
- 常量使用 `UPPER_SNAKE_CASE`
- 枚举值优先使用清晰的字符串字面量，不要用难懂缩写

示例：

- `session_manager.py`
- `approval_service.py`
- `ArticleWorkflowRun`
- `WAITING_APPROVAL`

### 2.2 文档文件

- 设计文档使用 `kebab-case`
- 里程碑设计文档命名固定为：
  - `m1-runtime-skeleton.md`
  - `m2-tooling-approval.md`
  - `m3-article-workflow.md`
  - `m4-ux-surface.md`
  - `m5-stabilization.md`
- 验收和模板文档同样使用 `kebab-case`

### 2.3 测试文件

- 测试文件使用 `test_<unit>.py`
- 名称应直接体现被 pin 的行为，而不是实现细节

优先：

- `test_run_recovers_after_approval.py`
- `test_workflow_checkpoint_is_distinct_from_runtime_checkpoint.py`

避免：

- `test_helpers.py`
- `test_misc.py`

### 2.4 运行产物和业务文档

- Runtime 相关目录名保持稳定且语义明确：
  - `runtime/sessions/`
  - `runtime/runs/`
  - `runtime/approvals/`
- 文章产物命名遵循 `SPEC.md`
  - `intent.md`
  - `research.md`
  - `brief.md`
  - `plan-v{round}.md`
  - `draft-v{round}.md`
  - `review-v{round}.md`
  - `fact-check.md`
  - `final.md`

不要引入同义但不一致的名称，例如：

- `review_notes.md`
- `draft_final_v2.md`
- `runtime_state.json` 和 `run.json` 并存但语义重叠

---

## 3. Comments And Documentation

### 3.1 注释原则

- 注释解释“为什么”与“边界”，不要解释显而易见的“做了什么”。
- 当状态机、恢复路径、审批逻辑存在隐含约束时，必须写注释。
- 避免冗余注释，例如“给变量赋值”这类描述。

适合加注释的场景：

- 为什么某个状态转换必须走 `RunLifecycle`（而不是直接操作 store）
- approval 被拒绝后为什么进入 `WAITING_HUMAN` 而不是 `FAILED`
- workflow checkpoint 和 runtime checkpoint 的语义分界

### 3.2 Docstring 要求

- 新增的公共类、公共函数、公共协议、公共数据结构应有 docstring。
- docstring 至少说明：
  - 这个对象的职责
  - 它不负责什么
  - 关键输入输出或状态含义

以下对象默认要写 docstring：

- Runtime manager / store / service
- Workflow models / orchestrator
- Approval 和 validation 相关核心类型

### 3.3 设计文档要求

`M1 / M2 / M3` 的设计文档必须包含：

- 背景
- 目标
- 非目标
- 模块设计
- 数据与状态
- 输入输出与数据流
- 错误与恢复
- `Tests that pin behavior`
- 测试与验收
- validator checklist

`M4 / M5` 的轻量设计文档至少包含：

- 本阶段改动点
- 实现边界
- `Tests that pin behavior`
- 验收清单
- validator checklist

---

## 4. Keep The Docs In Sync

这是本仓库的硬约束。

只要改动影响以下任一内容，就必须同步更新对应文档：

- Runtime 边界
- Workflow 状态
- Approval 语义
- Artifact 命名
- 里程碑完成定义
- Validation gate

最少同步规则：

- 如果改动系统边界或数据模型，更新 `SPEC.md`
- 如果改动里程碑、完成定义、验收机制，更新 `PLAN.md`
- 如果改动当前实现对应的里程碑方案，更新对应 `docs/design/*.md`
- 如果改动 validator 的输入/输出/职责，更新 `docs/validation/acceptance-validator.md`
- 如果改动验收报告结构，更新 `docs/validation/report-template.md`
- 如果改动引入新的规格解释、刻意偏离、重要取舍或开放问题，更新 `implementation-notes.md`

不要出现以下情况：

- 代码已经实现 `WAITING_APPROVAL`，但 `SPEC.md` 没写
- 计划要求 validator 阻断验收，但设计文档没有 validator checklist
- 新增行为被测试覆盖了，但设计文档中的 `Tests that pin behavior` 没更新

### 4.1 Implementation Notes

`implementation-notes.md` 是规格与实现之间的解释层。

- `SPEC.md` 写系统应该是什么
- `PLAN.md` 写系统如何分阶段推进
- `docs/design/*.md` 写某个阶段怎么设计
- `implementation-notes.md` 写实际落地时如何解释、收窄、偏离或取舍

在进行架构、运行时、工作流、UI、验证或规格相关改动前，必须读取 `implementation-notes.md`。

需要更新 `implementation-notes.md` 的情况：

- 实现对 `SPEC.md` / `PLAN.md` 做了新的解释
- 有意偏离了规格，并且不是临时 bug
- 在多个方案之间做了重要取舍
- 原有 open question 被确认，需要转为 design decision
- 发现新的 open question，需要后续确认

不需要更新 `implementation-notes.md` 的情况：

- 普通 bug 修复，没有改变设计解释
- 变量名、格式、测试小修补
- 临时进度记录

---

## 5. Implementation Order Rule

这是本仓库的硬约束，与“先写代码后补文档”直接对立。

### 5.1 测试骨架先行

每个里程碑或高风险改动在写生产代码之前，必须先根据设计文档建立测试骨架：

1. 先在 `docs/tasks/` 下创建任务工单，填写 `in_scope_files` 与 `planned_tests`
2. 从设计文档的 `Tests that pin behavior` 中提取测试名，并写入该任务工单
3. 在 `tests/` 下创建对应的测试文件和空测试函数
4. 测试可以先 `pass`（如 `assert True`）或 `pytest.skip("TODO")`，但骨架必须存在
5. 运行 `scripts/check_test_skeleton_gate.py --strict`
6. 只有 gate 通过后，才开始写生产代码

任务工单要求：

- 文件放在 `docs/tasks/`
- 必须使用 YAML frontmatter
- 至少包含：
  - `task_id`
  - `milestone`
  - `title`
  - `status`
  - `pre_implementation_gate`
  - `in_scope_files`
  - `planned_tests`

`scripts/check_test_skeleton_gate.py` 会检查：

- 任务工单 schema 是否完整
- `planned_tests` 是否都已存在于 `tests/`
- 这些测试当前是否仍是 stub skeleton
- 当前改动的生产代码文件是否被某个任务工单覆盖

如果任务工单不存在，或测试骨架不存在，则不允许视为“可开始实现”。

### 5.2 设计→实现映射检查

每个里程碑写完后，必须产出 `docs/validation/m{number}-impl-map.md`：

```markdown
- [x] M2-D001 -> `app/runtime/tool_router.py::ToolRouter.dispatch`
- [x] M2-T001 -> `test_fs_write_produces_approval_request_before_real_write`
```

规则：

- milestone 设计文档中的关键声明必须带稳定 `design_id`
- `Tests that pin behavior` 中的测试条目必须带稳定 `test_id`
- `m{number}-impl-map.md` 只能引用这些 ID，不能自由发挥新描述
- 自动化检查以 `app/validation/contracts.py` 和 `app/validation/parsers.py` 为代码级真相源

验收时 validator 用这张表做 spot check。如果 design id 找不到对应实现，视为 blocker。

### 5.3 自动化检查

新增 `scripts/check_impl_map.py`，自动扫描：
- milestone design doc 中的 `design_id` / `test_id` 是否都被 impl-map 覆盖
- impl-map 中的代码引用是否真实存在
- impl-map 中的测试引用是否对应真实测试函数
- impl-map 中是否出现 design doc 未声明的未知 ID

新增 `scripts/check_validation_report_schema.py`，自动扫描：
- 验收报告是否使用 YAML frontmatter
- 必填字段是否齐全
- `pass/fail` 与 `blockers` 是否自洽

说明：

- 文档仍然是设计真相源
- 但校验规则、milestone 映射、报告 schema 必须收敛在代码模块中，避免每个脚本复制一套规则
- 当“文档声明”和“代码架构约束”冲突时，先修正两者，再允许实现继续推进

---

## 6. Tests That Pin Behavior

每个高风险改动都应至少新增或更新一类“锁行为测试”，用于保护外部可观察行为不漂移。

优先 pin 以下行为：

- session 与 run 的身份边界
- event log 的关键顺序
- approval 是否真正阻断执行
- approval 通过后是否恢复，而不是偷偷重跑
- workflow checkpoint 与 runtime checkpoint 是否分离
- CLI 与 UI 是否共享同一底层语义

测试应优先验证：

- 状态变化
- 事件序列
- 可观察产物
- 恢复语义

而不是只验证：

- 某个 helper 是否被调用
- 某个私有函数内部细节
- 某个 mock 的调用次数

如果行为变化是有意的：

- 更新对应测试
- 更新设计文档中的 `Tests that pin behavior`
- 更新相关 `SPEC.md` / `PLAN.md`

---

## 6. Runtime And Workflow Boundaries

- Runtime Core 负责：
  - session
  - run
  - tool routing
  - approvals
  - event/state persistence
  - recovery
- Workflow Layer 负责：
  - stage progression
  - artifact contract
  - business checkpoints
  - orchestration between agents

不要把两层语义混在一起。

典型错误：

- 在 workflow 代码里偷偷实现权限审批
- 在 runtime 层硬编码文章阶段
- 用共享内存对象替代显式 artifact handoff

---

## 7. Acceptance And Validation

每个里程碑的完成必须满足三段：

1. `Design Ready`
2. `Implementation Acceptance`
3. `Independent Validation Gate`

`Acceptance Validator` 是阻断型角色，不是建议型角色。

要求：

- validator 不参与实现
- validator 不修改代码
- validator 先报 blocker，再报风险
- validator 如果发现验收标准过弱，必须要求先修计划或设计文档

所有里程碑都应产出结构化验收报告，使用：

- `docs/validation/report-template.md`

---

## 8. File Size And Organization

- 优先小模块，避免单文件持续膨胀
- 当文件接近高频改动中心时，优先抽模块而不是继续追加功能
- 如果一个文件同时承担：
  - 数据模型
  - 状态流转
  - I/O
  - 审批逻辑
  - UI 映射
  通常说明它已经太大了

硬约束：

- **任何 Python 模块文件不得超过 800 行有效代码**。如果超过，必须先拆分再追加功能。
- 拆分判断标准：看该文件是否同时承担两类以上不同职责（如决策 + Prompt 构建 + 数据加载）。
- 拆分后，原文件保留核心入口和调度逻辑，被抽出的逻辑放入职责单一的协作模块。

建议：

- store、service、model、orchestrator 分开
- runtime 和 workflow 不共用一个“万能模块”

---

## 9. When Changing Public Behavior

如果改动会改变外部可观察行为，提交时应一并更新：

1. 代码
2. 对应测试
3. 对应设计文档中的 `Tests that pin behavior`
4. 必要时更新 `SPEC.md`
5. 必要时更新 `PLAN.md`

这条规则适用于：

- 新状态
- 新审批语义
- 新 artifact
- 新 CLI 行为
- 新 UI 交互
- 新 validator 输入输出

---

## 10. Defaults For This Repo

- 默认单用户、本地运行
- 默认优先可恢复、可审计
- 默认不为了“快实现”破坏 runtime/workflow 分层
- 默认先补文档和测试，再接受结构性行为改动完成
- 默认把未来 `story workflow` 扩展当作设计约束之一

---

## 11. Runtime Invariants

以下约束已从“文档约定”转化为“代码机制”。这些约束必须由封装 API、类型边界或运行期断言保障；调用者不应靠约定手工维护。一旦被绕过，问题应在运行期或测试中被优先暴露，而不是事后靠文档兜底。

自动化检查见 `scripts/`；新增或修改不变量时必须通过这些检查。

| 不变量 | 机制位置 | 违反后果 | 验证测试 |
|---|---|---|---|
| append-first（事件必须先于状态落盘） | `app/runtime/run_lifecycle.py` | 崩溃恢复时状态与事件不一致 | `test_append_first_contract_on_failure_path` |
| session 消息按 `session_id` 分桶持久化（默认不会跨 session 读写消息） | `app/runtime/session_manager.py` | 上下文串扰 | `test_sessions_have_independent_message_history` |
| 工具审批在真实 mutation 前阻断执行 | `app/runtime/run_engine.py` + `app/tools/fs_write.py` | 未经审批的文件写入被静默执行 | `test_fs_write_produces_approval_request_before_real_write` |
| 恢复继续使用同一 `run_id` | `app/runtime/run_engine.py` | 审批恢复后事件 log 碎片化，无法完整追溯 | `test_run_resumes_from_same_run_id_not_new_run` |

### 11.1 准入规则

新增不变量进入上表前必须满足：

1. **已机制化**：不能是 checklist 或注释提醒，必须是封装 API、类型约束、或运行期断言
2. **已测试**：CLAUDE.md 表格中引用的测试名必须真实存在（由 `scripts/check_runtime_invariant_tests.py` 自动验证）；机制不可绕过的语义仍需人工 review 确认
3. **已同步**：对应设计文档的 `Tests that pin behavior` 必须更新

### 11.2 识别信号

以下信号说明某条约定需要被机制化：

- 违反后无法事后修复（如 append-first）
- 违反后不会立即报错（如 session 隔离被打破但测试仍可能通过）
- 在多处重复出现（如 runtime/workflow 分层边界）

---

## 12. Blind Case Writer + Test Intent Freeze

### 核心概念

| 概念 | 说明 |
|------|------|
| Test Intent | 冻结的 YAML 定义层，位于 `docs/testing/*.yaml` |
| Acceptance Test | 受保护的验收测试，位于 `tests/acceptance/*.py` |
| Blind Case Writer | 独立 Agent，只读需求层，不读实现 |

### 目录结构

```
docs/testing/                    # Test intent 冻结层
  m3-review-retry-test-intent.yaml
  change-requests/
tests/acceptance/               # 受保护验收测试
  test_m3_review_retry_acceptance.py
```

### 四层信息隔离

| 层 | 内容 | 可见性 |
|----|------|--------|
| Requirement Surface | `SPEC.md`, `PLAN.md`, design docs | 所有人 |
| Test Intent Surface | `docs/testing/*.yaml` | Blind Case Writer 写，Implementer 读 |
| Implementation Surface | `app/`, `tests/unit/`, `tests/integration/` | Implementer 读写 |
| Validation Surface | `docs/validation/`, validation reports | Validator 读写 |

### 四个自动化 Gate

| Gate | 脚本 | 检查内容 |
|------|------|---------|
| 1 | `check_test_intent_schema.py` | test intent YAML schema 完整性 |
| 2 | `check_acceptance_tests_follow_intent.py` | 反作弊：私有方法调用、状态直接修改、public_entrypoint bypass |
| 3 | `check_implementer_did_not_modify_frozen_test_intent.py` | test intent 修改必须有 change request |
| 4 | `check_acceptance_test_edits_require_justification.py` | acceptance test 修改必须有 justification |

### Blind Case Writer 启动

**Claude Code**: 使用独立 session，通过 `/agent` 命令启动：

```
/agent blind-case-writer
```

Agent 配置在 `.claude/agents/blind-case-writer.md`。

**Codex**: 通过文件权限隔离：
```bash
chmod -R o-r app/ tests/
chmod -R o+r docs/design/ docs/tasks/ SPEC.md PLAN.md
```

### Change Request

当 frozen test intent 必须修改时：
1. 创建 `docs/testing/change-requests/<task_id>-<timestamp>.md`
2. 包含：`original_intent`, `reason`, `is_design_change`, `affected_tests`

---

## 13. Article Writing Workflow

当任务是“写一篇新文章”或“按写作工作流跑一遍”时，按以下流程执行：

```text
定位/意图澄清 -> 研究 -> 计划/合同 -> 初稿 -> 评审 -> 重写或进入事实核验 -> 定稿 -> 发布 -> 更新消费路径
```

该流程应与 `app/workflows/article/spec.py` 的 actor、artifact 和 stage contract 保持一致。

### 13.1 Agent 角色

| Agent | 文件 | 职责 |
|---|---|---|
| Intent Clarifier | `intent-clarifier-agent.md` | 澄清写作任务，识别歧义，给出方向选项并推荐文章目标 |
| Researcher | `researcher-agent.md` | 收集和分类来源，区分主内容源和参考材料，暴露证据缺口 |
| Planner | `planner-agent.md` | 基于 intent 和 research 生成 brief、plan、contract，并在评审失败后修订计划 |
| Contract Validator | `contract-validator-agent.md` | 校验 plan/contract 是否可执行、覆盖 intent、来源是否足够 |
| Writer | `writer-agent.md` | 按当前 plan 生成 draft，并在需要时根据计划修订继续写作 |
| Reviewer | `reviewer-agent.md` | 按 brief、research 边界和当前 plan 评审 draft，给出分数和 verdict |
| Fact-Checker | `fact-checker-agent.md` | 核验事实、解释和时效性风险，决定是否可发布或需要 checkpoint |
| Finalizer | `writer-agent.md` | 处理事实核验阻塞项并生成 final |

### 13.2 定位卡

写新文章前必须先完成文章定位卡。定位不清时，不进入写作阶段。

```markdown
# 文章定位卡

- 主题：
- 系列：
- 文章类型：入门 / 设计 / 架构 / 进阶 / 实战
- 目标读者：
- 这篇文章解决什么问题：
- 这篇文章不解决什么问题：
- 在系列中的位置：
- 前置文章：
- 下一篇建议：
- 主内容源：      # 必填，这篇文章的核心内容从哪来
- 参考材料：       # 选填，仅作参考，不作为主要来源
- 是否基于旧稿改写：是 / 否
- 旧稿路径：
```

主内容源填写规则：

- 官方文档链接：用于入门文章，优先一手资料
- 实战经验总结：用于实战型文章
- 架构设计文档：用于设计/架构型文章
- 旧稿改写：注明原稿路径，并写清与旧稿的核心差异

### 13.3 写作与验收

意图澄清：

```text
请以 Intent Clarifier 身份，根据文章定位卡澄清写作目标，并生成 intent artifact
```

研究：

```text
请以 Researcher 身份，根据 intent 和主内容源生成 research artifact
```

计划：

```text
请以 Planner 身份，根据 intent 和 research 生成 brief、plan 和 contract
```

合同校验：

```text
请以 Contract Validator 身份，校验 plan 和 contract 是否可执行
```

初稿：

```text
请以 Writer 身份，根据 brief、plan 和 contract 生成 draft
```

评审：

```text
请以 Reviewer 身份，根据 brief、research、plan 和 reviewer-agent.md 评审 draft
```

重写：

```text
请以 Planner/Writer 身份，根据 review 意见修订 plan 或重写 draft
```

事实核验：

```text
请以 Fact-Checker 身份，根据 fact-checker-agent.md 核验最新通过评审的稿件
```

定稿：

```text
请以 Finalizer 身份，根据 fact-check 结果生成 final
```

评审通过标准：

- 任一关键项不低于 3 分
- 总分不低于 38 分
- 没有明显定位错误和结构错误

失败回退：

- intent 连续澄清仍不清楚：回到定位卡重做文章定位
- contract validation 不通过：回到 Planner 修订 plan/contract
- Reviewer 连续两轮不通过：回到定位卡重做文章定位
- Fact-Checker 标出大量高风险事实：暂不发布，先补来源或改写为低断言表述
- 入门文章写成中高阶内容摘要：回到定位卡，检查主内容源选择是否正确

### 13.4 多来源文章

当文章有多个主内容源时：

- 区分通用与特有：明确标注哪些是通用原则，哪些是特定来源的贡献
- 通用优先结构：先展示通用内容，再展示各来源特有内容
- 必须注明来源：每个特有内容都要标注来源，避免读者混淆
