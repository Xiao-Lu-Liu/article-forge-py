# M5 Intent Clarification Loop Control 设计文档

> 状态：implemented (2026-05-14)

## 背景

当前意图澄清链路存在两个核心体验问题：

- 关键词误判导致死循环：即使模型已写出“当前仍不清楚的地方：无”，只要命中标题关键词，仍可能被判定为 `WAITING_HUMAN`。
- 推荐方向不可操作：模型输出“推荐方向 A/B/C”，但 UI 无结构化选择控件，用户只能继续自由文本回答，导致状态难收敛。

这与主流编程助手的成熟实践不一致：成熟系统通常使用结构化状态驱动流转，文本仅用于展示。

## 目标

- [design_id: M5C-D001] 将意图澄清流转改为“结构化字段优先”，不再依赖正文关键词决定状态。
- [design_id: M5C-D002] 提供可交互的“推荐方向选择”（A/B/C），支持用户一键确认方向。
- [design_id: M5C-D003] 引入防循环机制（澄清轮次上限 + 自动收敛策略）。
- [design_id: M5C-D004] 保持与现有审批/恢复机制兼容，不破坏 `approved_once -> resume same run` 语义。

## 非目标

- 不在本里程碑引入多用户协作或权限模型。
- 不重写整套文章 workflow stage 规则。
- 不强制替换历史 artifact 文本格式（允许过渡期兼容）。

## 根因分析

### 根因 1：判定信号混用

当前实现同时使用：
- 结构化字段（如 `intent_status`, `can_proceed`）
- 文本关键词（如“当前仍不清楚的地方”“推荐方向”“可选方向”）

结果：当结构化语义与文案共存时，关键词可能覆盖真实状态，造成误判。

### 根因 2：协议输出与 UI 能力不对齐

输出协议要求模型给“推荐方向”，但 UI 不提供结构化选择入口，导致“建议”无法转化为状态输入，系统持续追问。

### 根因 3：缺少循环保险

没有明确的 `max_clarification_rounds` 与超限降级策略，导致异常输入或弱收敛时会反复进入澄清。

## 方案概览

采用“单一真相源 + 结构化交互 + 轮次保险”的三段式方案：

1. **单一真相源**：仅结构化字段驱动状态机。
2. **结构化交互**：推荐方向渲染为单选控件。
3. **轮次保险**：超过澄清上限后自动收敛或升级人工处理。

## 协议设计

### Intent Clarifier 结构化输出（v2）

[design_id: M5C-D005] 约定 `intent_clarifier` 输出 machine-readable JSON（可在 markdown code block 中），最小字段如下：

```json
{
  "protocol_version": "intent_v2",
  "intent_status": "ready | needs_clarification",
  "can_proceed": true,
  "summary": "...",
  "questions": ["..."],
  "options": [
    {"id": "A", "title": "...", "tradeoff": "..."},
    {"id": "B", "title": "...", "tradeoff": "..."}
  ],
  "recommended_option_id": "A",
  "selected_option_id": null,
  "evidence_gaps": ["..."],
  "next_action_hint": "enter_research | wait_human"
}
```

约束：
- [design_id: M5C-D006] `intent_status=ready` 时，`questions` 必须为空或全空白。
- [design_id: M5C-D007] `can_proceed=true` 时，workflow 不得因正文关键词进入 `WAITING_HUMAN`。
- [design_id: M5C-D008] 允许正文保留“当前仍不清楚的地方：无”作为展示文案，但不参与判定。

## 状态机设计

### Workflow 状态判定优先级

[design_id: M5C-D009] 意图阶段流转优先级：

1. 先读结构化 JSON（`intent_v2`）。
2. JSON 合法时，仅按 JSON 判定：
   - `intent_status=needs_clarification` 或 `can_proceed=false` -> `WAITING_HUMAN`
   - `intent_status=ready` 且 `can_proceed=true` -> 推进下一 stage
3. JSON 不合法时，进入兼容降级：
   - 优先尝试旧结构字段提取
   - 再失败才走关键词兜底

[design_id: M5C-D010] 为避免循环，新增 `clarification_round` 计数：
- 每次进入 `WAITING_HUMAN` +1
- 超过 `max_clarification_rounds`（建议默认 2）触发降级

### 超限降级策略

[design_id: M5C-D011] `clarification_round > max` 时：
- 若有 `recommended_option_id`，自动采用并继续（记录事件）。
- 若无推荐方向，转为 `WAITING_CHECKPOINT`，要求人工明确选择。

## UI 交互设计

### Workflow Detail

[design_id: M5C-D012] 新增“推荐方向”卡片：
- 展示 `options`（A/B/C）及 tradeoff
- 单选一个 `selected_option_id`
- 点击“Confirm Direction”后写回 workflow（结构化字段）

[design_id: M5C-D013] “Send Clarification Answer”保留为自由文本补充，但优先消费 `selected_option_id`。

[design_id: M5C-D014] “Detected clarification content...”改为“Structured Clarification Status”，展示：
- `intent_status`
- `can_proceed`
- `clarification_round / max`

### Approval Center

[design_id: M5C-D015] 审批视图新增结构化摘要预览（只读）：
- `intent_status`
- `questions_count`
- `recommended_option_id`

## 数据模型变更

[design_id: M5C-D016] `ArticleWorkflowRun` 增加字段：
- `clarification_round: int = 0`
- `max_clarification_rounds: int = 2`
- `selected_option_id: str | None = None`
- `recommended_option_id: str | None = None`
- `intent_protocol_version: str | None = None`

[design_id: M5C-D017] `human_prompt` 与 `human_feedback` 保留，但只作为展示与补充输入，不作为唯一判定源。

## 兼容策略

[design_id: M5C-D018] 过渡期支持旧输出：
- 没有 `intent_v2` JSON 时，继续使用旧提取器
- 但当解析到 `can_proceed=true` 时，必须短路关键词判定

[design_id: M5C-D019] 保留现有 artifact 文件写入行为，不强制变更老文件格式。

## 事件与日志

[design_id: M5C-D020] 新增事件：
- `workflow.intent.protocol.parsed`
- `workflow.intent.protocol.invalid`
- `workflow.intent.option.selected`
- `workflow.intent.autoproceed.on_max_round`

## 实施阶段

### Phase 1: 协议与判定收敛

- 增加 `intent_v2` 解析器
- 改写 `extract_intent_clarification_prompt` 判定优先级
- 增加 `can_proceed=true` 短路

### Phase 2: UI 结构化选择

- Workflow Detail 增加 options 单选与确认按钮
- Service 增加 `select_intent_option(slug, option_id)`

### Phase 3: 防循环机制

- 引入 `clarification_round` 与 `max_clarification_rounds`
- 实现超限自动收敛 / 升级 checkpoint

## 验收标准

- [design_id: M5C-D021] 当输出包含“当前仍不清楚的地方：无”且 `can_proceed=true` 时，workflow 必须推进，不得进入 `WAITING_HUMAN`。
- [design_id: M5C-D022] 用户可在 UI 中直接选择推荐方向，不必仅靠自由文本回复。
- [design_id: M5C-D023] 任意场景下澄清回合不会无限增长；超过上限后进入收敛路径。
- [design_id: M5C-D024] 现有审批恢复语义不回归：`approve -> same run resume` 仍成立。

## Tests that pin behavior

- [test_id: M5C-T001] `test_intent_v2_ready_with_empty_questions_returns_none`: `intent_v2 + can_proceed=true + questions=[]` 且正文含“当前仍不清楚的地方”时，必须判定可继续推进。
- [test_id: M5C-T002] `test_intent_v2_needs_clarification_returns_questions`: `intent_v2 + needs_clarification + can_proceed=false` 时，必须进入澄清问题路径。
- [test_id: M5C-T003] `test_extract_intent_options_from_intent_v2_json`: 结构化 `options` 与 `recommended_option_id` 必须被稳定提取，用于 UI 推荐方向交互。
- [test_id: M5C-T004] `test_begin_workflow_step_auto_resolves_intent_max_round_checkpoint`: 澄清超限后系统必须进入收敛路径（checkpoint 自动解析或 blocked）。
- [test_id: M5C-T005] `test_intent_clarification_exceed_max_rounds_with_recommendation_autoproceeds`: 澄清超限且有推荐方向时，必须自动收敛并继续流程。
- [test_id: M5C-T006] `test_approval_resolution_resumes_same_run`: 审批通过后保持 `approve -> same run resume` 语义，不切换到新 run。
- [test_id: M5C-T007] `test_extract_intent_structured_summary_from_payload_content`: Approval Center 必须能从 intent 结构化 payload 中提取并展示 `intent_status/questions_count/recommended_option_id`。
- [test_id: M5C-T008] `test_intent_clarification_loops_until_ready_with_realistic_article_input`: intent_clarifier 必须能进行多轮澄清，用户答案必须被注入后续 run，直到 intent 明确后才推进 stage。
- [test_id: M5C-T009] `test_intent_clarification_exceed_max_rounds_with_feedback_autoproceeds`: 澄清超限且有人类反馈时，必须基于反馈自动收敛并继续流程。
- [test_id: M5C-T010] `test_minimal_e2e_workflow_intent_choice_answer_resume_to_research`: 端到端链路验证：intent 澄清 -> 选择推荐方向/回答 -> 恢复推进 -> research。
- [test_id: M5C-T011] `test_research_web_search_records_backend_and_sources`: research 阶段调用 web_search 后，research artifact 必须包含 backend 和 sources 字段。

## 实现落点（代码）

- 结构化协议解析与优先判定：
  - `app/workflows/article/intent_clarification.py`
- 意图阶段状态机与防循环收敛：
  - `app/workflows/article/orchestrator.py`
- Workflow 持久化字段扩展：
  - `app/workflows/article/models.py`
- UI 推荐方向选择与状态展示：
  - `app/ui/pages/workflow_detail.py`
- 提交答案与方向选择持久化：
  - `app/service/workflow_service.py`

## UI 手工验证清单

### Case 1：澄清完成后正常推进（不进入死循环）

1. 创建一个新 workflow，触发 intent clarifier 输出澄清问题。
2. 在 Workflow Detail 中提交澄清答案（可选推荐方向 + 文本）。
3. 再次运行后，当 intent 输出 `can_proceed=true`（即使正文包含“当前仍不清楚的地方：无”），workflow 应推进到 `intent_ready`，不再停留 `waiting_human`。

### Case 2：超限且有推荐方向 -> 自动收敛

1. 构造连续多轮 `needs_clarification` 的场景，并在 intent 输出带 `recommended_option_id`。
2. 确认 `clarification_round` 超过 `max_clarification_rounds` 后：
   - workflow 不再继续追问；
   - 自动采用 `selected_option_id` 或 `recommended_option_id`；
   - workflow 继续推进。
3. 在事件中确认 `workflow.intent.autoproceed.on_max_round`。

### Case 3：超限且无推荐方向 -> 升级 checkpoint

1. 构造连续多轮 `needs_clarification` 且无推荐方向的场景。
2. 确认超限后 workflow 状态为 `waiting_checkpoint`，出现人工决策点。
3. 解决 checkpoint 后 workflow 恢复执行。

### Case 4：历史兼容与审批恢复不回归

1. 旧格式 intent 文本仍能显示澄清问题并提交答案。
2. `approve -> same run resume` 语义保持不变（运行 ID 不应切换为新 run）。
