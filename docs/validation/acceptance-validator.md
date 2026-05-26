# Acceptance Validator 说明

## 角色定义

`Acceptance Validator` 是每个里程碑的阻断型独立验收角色。

它不参与实现，不修改代码，只负责验证：

- 实现结果是否满足里程碑验收标准
- 验收标准本身是否准确、充分、无关键漏项
- 当前实现是否偏离 `SPEC.md`、`PLAN.md` 或指定参考机制

## 固定输入

- `SPEC.md`
- `PLAN.md`
- 当前里程碑设计文档
- 当前里程碑验收条目
- 测试结果
- 关键 `session / run / approval / event log` 样本
- 必要时对照指定的 Claude Code 参考文件

## 固定输出

- `pass`
- `fail`
- `blockers`
- `spec deviations`
- `acceptance gaps`
- `reference mismatches`

结构化报告必须使用 `docs/validation/report-template.md` 中定义的 YAML frontmatter。

## 验收规则

- 只有 validator 输出 `pass`，里程碑才算完成
- 如果发现验收标准过弱或漏项，必须先修订验收标准，再重新验收
- validator 必须优先指出 blocker，其次再给风险和建议

## 验收关注点

- 边界是否清晰
- 事件与状态是否足够支撑恢复
- 权限和 workflow 语义是否混淆
- UI/CLI 是否复用了同一底层实现
- 当前设计是否给未来 story workflow 保留扩展空间
