# M5 Intent Protocol Migration & Compatibility 方案

> 状态：draft for review

## 目标

在不破坏现有 workflow/case 的前提下，将意图澄清从 legacy 文本判定迁移到结构化协议（intent_v2）。

- [design_id: M5M-D001] 保证旧 case 可继续运行
- [design_id: M5M-D002] 新 case 默认使用结构化协议
- [design_id: M5M-D003] 避免“当前仍不清楚的地方”关键词误判死循环
- [design_id: M5M-D004] 提供可回滚的灰度切换路径

## 范围

- 包含：协议读取、状态判定、UI 展示、回归测试
- 不包含：重写全部历史 artifact、重构整套 stage 规则

## 核心原则

1. 读兼容（Read Compatible）
2. 写升级（Write Forward）
3. 判定短路（Status Short-circuit）
4. 可回滚（Reversible Rollout）

## 版本与模式

[design_id: M5M-D005] 引入运行模式：

- `legacy`: 仅旧逻辑
- `hybrid`（默认迁移期）: 新协议优先，旧逻辑兜底
- `v2`: 仅结构化协议（严格模式）

建议配置项：
- `AFPY_INTENT_PROTOCOL_MODE=legacy|hybrid|v2`

## 判定优先级（兼容规则）

[design_id: M5M-D006] 在 `hybrid` 模式下，判定顺序：

1. 尝试解析 `intent_v2` JSON
2. 解析成功：仅按结构化字段判定
3. 解析失败：回退 legacy 解析
4. legacy 解析到 `can_proceed=true` 时，必须短路推进，不再走关键词阻断

[design_id: M5M-D007] 禁止仅凭标题关键词（例如“当前仍不清楚的地方”）直接进入 `WAITING_HUMAN`。

## 新旧输出并存策略

[design_id: M5M-D008] 新输出采用双通道：
- `machine_readable_json`（intent_v2）
- `human_readable_markdown`

[design_id: M5M-D009] 历史文件不做批量改写：
- 旧 artifact 原样保留
- 新 run 逐步覆盖为 v2 风格

## 旧 case 兼容处理

[design_id: M5M-D010] 对历史 case 的要求：
- 不要求重跑全部历史 run
- 需要保证“从历史 session 继续 step”不崩溃
- 允许 legacy 输出继续展示，但状态由兼容判定层兜底

[design_id: M5M-D011] 对已知高风险历史：
- 含 tool_call 脏序列的 session，继续沿用 runtime sanitize 清理
- 含“无问题但仍命中关键词”文本的 session，依赖 `can_proceed` 短路推进

## 回滚策略

[design_id: M5M-D012] 任意阶段异常可快速回滚：
- 将 `AFPY_INTENT_PROTOCOL_MODE` 切回 `legacy`
- 不需迁移数据，不需修改历史文件

[design_id: M5M-D013] 回滚触发条件建议：
- v2 解析失败率持续超阈值（如 >5%）
- 澄清回合均值显著上升
- 出现阻塞级别 UI 功能退化

## 分阶段实施

### Phase A: 判定短路与读兼容（低风险）

- 加入 `intent_v2` 解析器（不强制）
- 实现 `can_proceed=true` 短路推进
- 保留 legacy 全量兜底

验收：
- “当前仍不清楚的地方：无”不再导致死循环

### Phase B: 写升级与 UI 结构化展示（中风险）

- intent_clarifier 输出双通道
- Workflow Detail 显示结构化状态
- 推荐方向以选项控件渲染

验收：
- 用户可直接选择推荐方向
- 自由文本输入仅作补充

### Phase C: 严格模式灰度（可选）

- 小流量开启 `v2`
- 监控稳定后扩大范围

验收：
- v2 解析成功率达标
- 回归用例全绿

## 测试计划

[design_id: M5M-D014] 测试矩阵分三类：

1. legacy only
- 旧格式输出仍可展示
- 可继续推进 stage

2. hybrid
- v2 成功时按结构化字段判定
- v2 失败时自动回退 legacy
- `can_proceed=true` 可短路推进

3. v2 strict
- 无合法 JSON 时明确失败并提示
- 有合法 JSON 时流程可完成

[design_id: M5M-D015] 回归重点：
- approval resume same run
- intent clarification 多轮交互
- 推荐方向选择后的状态收敛
- 防死循环（max rounds）

## 可观测性与指标

[design_id: M5M-D016] 建议新增指标：
- `intent_v2_parse_success_rate`
- `clarification_round_avg`
- `clarification_round_p95`
- `auto_fallback_to_legacy_count`
- `autoproceed_on_max_round_count`

[design_id: M5M-D017] 建议新增事件：
- `workflow.intent.protocol.parsed`
- `workflow.intent.protocol.fallback_legacy`
- `workflow.intent.protocol.short_circuit`
- `workflow.intent.protocol.mode_switched`

## 验收标准

- [design_id: M5M-D018] 旧 case 在 hybrid 下可继续运行，无强制重写
- [design_id: M5M-D019] “无问题”文案不再触发澄清循环
- [design_id: M5M-D020] 推荐方向可操作并能驱动状态
- [design_id: M5M-D021] 任意时刻可通过配置回滚到 legacy

