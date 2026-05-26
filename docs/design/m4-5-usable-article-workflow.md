# M4.5 Usable Article Workflow 设计文档

> 状态：draft for review

## 背景

M4 已经提供 CLI、Streamlit UI、Workflow Detail、Run Detail、Approval Center 和 Settings 页面，但当前系统仍然更像 runtime/workflow 状态面板，而不是一个可真正生成文章的工作台。

核心问题有两类：

- Python 版 runtime 没有直接复用旧版 `article-forge` 的文章生产协议内容
- UI 只暴露 workflow 状态和基础操作，没有提供从文章想法到最终稿的闭环体验

旧版 `article-forge` 的关键资产包括：

- `/Users/liuxiaolu/Documents/New project/article-forge/workflow-spec.yaml`
- `/Users/liuxiaolu/Documents/New project/article-forge/workflow.md`
- `/Users/liuxiaolu/Documents/New project/article-forge/intent-clarifier-agent.md`
- `/Users/liuxiaolu/Documents/New project/article-forge/researcher-agent.md`
- `/Users/liuxiaolu/Documents/New project/article-forge/planner-agent.md`
- `/Users/liuxiaolu/Documents/New project/article-forge/writer-agent.md`
- `/Users/liuxiaolu/Documents/New project/article-forge/reviewer-agent.md`
- `/Users/liuxiaolu/Documents/New project/article-forge/fact-checker-agent.md`
- `/Users/liuxiaolu/Documents/New project/article-forge/templates/*.md`

M4.5 的目标不是重新设计一套写作流程，也不是对旧版内容做重新归纳后再迁移，而是把旧版已经验证过的文章生产协议内容直接复制进 Python 版，并让 UI 支持最小可用的端到端文章生成。

## 目标

- [design_id: M45-D001] 直接复制旧版 `workflow-spec.yaml` 的文章阶段、artifact、actor、round、review、fact-check 规则到 Python 版业务契约
- [design_id: M45-D002] 创建 workflow 时接收并持久化文章需求，而不是只创建空 slug
- [design_id: M45-D003] UI 支持从文章 idea 到 artifact 展示的最小可用路径
- [design_id: M45-D004] 接入真实 LLM provider 配置，默认目标为 Kimi/OpenAI-compatible API
- [design_id: M45-D005] 审批通过后必须恢复同一 run 的执行，而不是只更新 approval 状态
- [design_id: M45-D006] Workflow Detail 必须显示 artifact 正文和下一步动作，而不是只显示状态字段
- [design_id: M45-D007] workflow checkpoint 必须有 UI 操作入口，用于处理 review fail / fact-check blocker 等业务决策

## 非目标

- 不实现多用户认证
- 不实现发布平台集成
- 不实现通用 workflow builder
- 不实现完整项目管理系统
- 不强制一次让所有旧版 agent 的全部高级写作风格细节都进入可执行闭环，但文本资产必须原样保留
- 不把 API key 持久化到仓库或 runtime 明文文件中

## 旧版工作流复制范围

### 必须直接复制

- [design_id: M45-D008] Artifact contract
  - `intent`
  - `research`
  - `brief`
  - `plan`
  - `draft`
  - `review`
  - `fact_check`
  - `final`
- [design_id: M45-D009] Actor contract
  - `intent_clarifier`
  - `researcher`
  - `planner`
  - `writer`
  - `reviewer`
  - `fact_checker`
- [design_id: M45-D010] Review pass policy
  - review verdict must be parsed
  - review score must be considered when available
  - failed review creates a workflow checkpoint or next-round plan path
- [design_id: M45-D011] Fact-check release gate
  - `low` risk may proceed to final
  - `medium/high` risk requires checkpoint or blocker handling
- [design_id: M45-D012] Human confirmation point after intent clarification
  - user can approve the selected direction before planning
  - user can provide adjustment feedback

### 可以后续接入执行

- series style guide support
- reading prior published articles from `finals/`
- tmux/Claude Code launcher compatibility
- advanced source retrieval fallback rules
- long-form article style rubric fine tuning

## 模块设计

- [design_id: M45-D013] `app/workflows/article/spec.py`
  Python 版 article workflow spec，承载 actor、artifact、round policy、release gate 等结构化契约
- [design_id: M45-D014] `app/workflows/article/input.py`
  定义 `ArticleWorkflowInput`，保存用户原始需求、目标读者、文章类型、参考资料、写作约束
- [design_id: M45-D015] `app/storage/prompt_store.py`
  管理从旧版 agent markdown 直接复制来的 prompt/template 文本
- [design_id: M45-D016] `app/llm/openai_compatible.py`
  OpenAI-compatible provider，用于 Kimi 等兼容接口
- [design_id: M45-D017] `app/service/workflow_service.py`
  扩展 workflow 创建、推进、artifact 查询、checkpoint resolution API
- [design_id: M45-D018] `app/ui/pages/dashboard.py`
  支持创建文章需求，而不是只输入 slug
- [design_id: M45-D019] `app/ui/pages/workflow_detail.py`
  支持文章需求、下一步动作、artifact 正文、checkpoint 操作和运行错误展示
- [design_id: M45-D020] `app/ui/pages/approval_center.py`
  审批后必须触发 resume 或明确显示无法 resume 的原因
- [design_id: M45-D021] `app/ui/pages/settings.py`
  显示 provider 配置状态和缺失项，不保存 API key

## 数据模型

### ArticleWorkflowInput

- [design_id: M45-D022] `ArticleWorkflowInput`
  - `slug`
  - `raw_idea`
  - `target_reader`
  - `article_type`
  - `source_materials`
  - `constraints`
  - `created_at`

规则：

- [design_id: M45-D023] `raw_idea` 必填，不能为空或全空白
- [design_id: M45-D024] `target_reader`、`article_type`、`source_materials`、`constraints` 可选，但必须持久化
- [design_id: M45-D025] 创建 workflow 后必须能恢复原始输入，用于重启后的继续执行
- [design_id: M45-D067] `slug` 支持中文字符、小写英文、数字和单个连字符；必须拒绝空格、路径分隔符、点号、下划线和大写英文，避免文件路径绕过

### ArticleWorkflowRun 扩展

- [design_id: M45-D026] `ArticleWorkflowRun` 需要关联 `input_ref` 或等价字段，指向持久化的 `ArticleWorkflowInput`
- [design_id: M45-D027] `ArticleWorkflowRun` 需要记录 `last_blocked_reason` 或等价字段，供 UI 展示
- [design_id: M45-D028] `ArticleWorkflowRun` 的 `artifact_index` 必须足以让 UI 列出和读取 artifact 正文

## Provider 配置

- [design_id: M45-D029] Provider 从环境变量读取配置
  - `AFPY_LLM_PROVIDER`
  - `AFPY_LLM_BASE_URL`
  - `AFPY_LLM_API_KEY`
  - `AFPY_LLM_MODEL`
- [design_id: M45-D030] `AFPY_LLM_PROVIDER=kimi` 使用 OpenAI-compatible adapter
- [design_id: M45-D031] provider 未配置时，`Step Workflow` 不允许伪成功；UI/CLI 必须显示明确错误
- [design_id: M45-D032] provider 错误必须写入 run/workflow 错误状态，不能只在终端输出

## WorkflowService API

- [design_id: M45-D033] `create_workflow(input: ArticleWorkflowInput) -> ArticleWorkflowRun`
- [design_id: M45-D034] `get_workflow_input(slug: str) -> ArticleWorkflowInput | None`
- [design_id: M45-D035] `step_workflow(slug: str, user_input: str | None = None) -> ArticleWorkflowRun`
- [design_id: M45-D036] `list_artifacts(slug: str) -> list[ArtifactMetadata]`
- [design_id: M45-D037] `read_artifact(slug: str, artifact_type: str, round: int | None = None) -> str`
- [design_id: M45-D038] `get_next_action(slug: str) -> WorkflowNextAction`
- [design_id: M45-D039] `resolve_checkpoint(slug: str, resolution: str, feedback: str | None = None) -> ArticleWorkflowRun`

规则：

- [design_id: M45-D040] UI 和 CLI 只能通过 service API 读取 input、artifact、checkpoint 和 next action
- [design_id: M45-D041] UI 不能直接读取 `ArticleStore`、`StateStore`、`CheckpointService`
- [design_id: M45-D042] service API 负责把底层错误转换成用户可理解的状态和消息

## UI 体验

### Dashboard

- [design_id: M45-D043] 创建表单必须包含：
  - slug
  - raw idea
  - target reader
  - article type
  - source materials
  - constraints
- [design_id: M45-D044] 创建成功后必须进入 workflow detail 或明确提供跳转
- [design_id: M45-D045] 创建时必须写入 `ArticleWorkflowInput`

### Workflow Detail

- [design_id: M45-D046] 页面必须显示 article input 摘要
- [design_id: M45-D047] 页面必须显示 next action，例如 `Run intent clarifier`、`Resolve checkpoint`、`Approve pending tool call`、`View final`
- [design_id: M45-D048] 页面必须提供 `Run Next Step`，且必须带入首次创建时的 raw idea
- [design_id: M45-D049] 页面必须显示 artifact 正文，至少支持 `intent / research / brief / plan / draft / review / fact_check / final`
- [design_id: M45-D050] 页面必须显示 blocked reason、failed reason 和最新 run error
- [design_id: M45-D051] 页面必须在 provider 未配置时禁用执行按钮或显示明确错误

### Approval Center

- [design_id: M45-D052] 审批项必须展示 scope、path/query、reason、content preview、run id
- [design_id: M45-D053] approve once / approve always / deny 后必须触发同一 run 的恢复
- [design_id: M45-D054] 如果恢复失败，页面必须显示恢复失败原因和 run id

### Checkpoint Panel

- [design_id: M45-D055] workflow 处于 `WAITING_CHECKPOINT` 时，UI 必须显示 checkpoint reason、prompt、stage、round
- [design_id: M45-D056] UI 必须支持至少两个 resolution：
  - continue
  - reject
- [design_id: M45-D057] resolution 后 workflow 必须继续使用同一 `workflow_run_id`

## 输入输出与数据流

1. 用户在 Dashboard 输入文章需求
2. `WorkflowService.create_workflow(input)` 校验并持久化 `ArticleWorkflowInput`
3. workflow 创建为 `IDEA_RECEIVED`
4. 用户在 Workflow Detail 点击 `Run Next Step`
5. `WorkflowService.step_workflow(slug)` 读取 workflow input，并将 raw idea 传给 `ArticleOrchestrator.step()`
6. orchestrator 选择当前 agent
7. runtime 使用配置好的 provider 执行 agent
8. agent 通过 tool 写入 artifact
9. 如需文件写入审批，runtime 创建 approval，workflow 显示 pending approval
10. 用户在 Approval Center approve 后，同一 run resume
11. workflow 更新 artifact index，并在 Workflow Detail 展示 artifact 正文
12. review/fact-check 触发业务 checkpoint 时，用户在 Checkpoint Panel resolution
13. final artifact 生成后 workflow 进入 `COMPLETED`

## 旧版 Artifact 映射

| 旧版路径 | Python 版最小路径 | 说明 |
|---|---|---|
| `intents/{slug}-intent.md` | `articles/{slug}/intent.md` | intent memo |
| `research/{slug}-research.md` | `articles/{slug}/research.md` | research memo |
| `briefs/{slug}-brief.md` | `articles/{slug}/brief.md` | stable brief |
| `plans/{slug}-plan-v{round}.md` | `articles/{slug}/plan-v{round}.md` | round plan |
| `drafts/{slug}-draft-v{round}.md` | `articles/{slug}/draft-v{round}.md` | draft |
| `reviews/{slug}-review-v{round}.md` | `articles/{slug}/review-v{round}.md` | review |
| `facts/{slug}-fact-check.md` | `articles/{slug}/fact-check-v{round}.md` | fact check |
| `finals/{slug}-final.md` | `articles/{slug}/final.md` | final |

说明：

- [design_id: M45-D058] M4.5 保留 Python 版当前 `ArticleStore` 的集中目录结构
- [design_id: M45-D059] UI 展示时必须使用旧版语义名称，让用户理解当前产物属于哪一步
- [design_id: M45-D060] 后续可增加旧版目录导入/导出，但不属于 M4.5 最小闭环

## 错误与恢复

- [design_id: M45-D061] provider 未配置时，workflow 不应推进 stage
- [design_id: M45-D062] provider 调用失败时，run 进入 `FAILED`，workflow 记录 `last_blocked_reason`
- [design_id: M45-D063] approval denied 时，workflow 必须显示 blocked/failed 原因
- [design_id: M45-D064] checkpoint rejected 时，workflow 进入 `BLOCKED` 并保留 checkpoint 记录
- [design_id: M45-D065] artifact 缺失或格式不合格时，workflow 必须阻断，而不是继续推进
- [design_id: M45-D066] 重启后，workflow 必须能从 `ArticleWorkflowRun + ArticleWorkflowInput + artifacts + runtime stores` 恢复

## Tests that pin behavior

- [test_id: M45-T001] `test_create_workflow_requires_article_idea`：创建 workflow 必须持久化非空 article idea
- [test_id: M45-T002] `test_ui_create_workflow_persists_article_input`：UI 创建文章时保存 slug 和 article input
- [test_id: M45-T003] `test_step_workflow_passes_raw_idea_to_first_agent`：首次 step 必须把 raw idea 传给 intent agent
- [test_id: M45-T004] `test_provider_missing_blocks_execution_without_stage_advance`：未配置 provider 时不允许伪成功推进
- [test_id: M45-T005] `test_approval_resolution_resumes_same_run`：approval approve 后恢复同一 run
- [test_id: M45-T006] `test_workflow_detail_displays_artifact_content`：Workflow Detail 显示 artifact 正文
- [test_id: M45-T007] `test_checkpoint_resolution_continues_same_workflow_run`：checkpoint resolution 后继续同一 workflow run
- [test_id: M45-T008] `test_old_article_forge_prompts_are_loaded_for_agents`：agent prompt 来自直接复制后的旧版角色文档
- [test_id: M45-T009] `test_final_artifact_visible_after_completed_workflow`：完成后 UI 可看到 final artifact 正文
- [test_id: M45-T010] `test_create_workflow_accepts_chinese_slug`：创建 workflow 支持中文 slug，同时保留路径安全限制
- [test_id: M45-T011] `test_later_agent_step_gets_non_empty_context_when_user_input_is_empty`：后续 agent 即使没有显式 user_input，也不能向 provider 发送空 user message
- [test_id: M45-T012] `test_checkpoint_feedback_is_passed_to_next_agent_run`：用户在 checkpoint 中填写的反馈必须进入下一次 agent run 的 user message
- [test_id: M45-T013] `test_unclear_intent_output_becomes_workflow_agent_question`：普通 assistant 输出中的 unclear 澄清问题应变成 workflow-level Agent Question
- [test_id: M45-T014] `test_structured_intent_clarification_output_becomes_agent_question`：结构化 intent_status/can_proceed 输出应稳定触发 Agent Question
- [test_id: M45-T015] `test_json_intent_clarification_output_becomes_agent_question`：JSON 协议输出应直接解析 questions，而不是依赖关键词
- [test_id: M45-T016] `test_pending_intent_write_allows_submit_clarification_before_approval`：intent fs_write 审批 pending 时，仍可先提交澄清答案

## 测试与验收

### 单元测试

- `ArticleWorkflowInput` validation
- provider config parsing
- OpenAI-compatible provider request mapping
- prompt/template loading
- artifact read/list service API
- next-action derivation

### 集成测试

- create workflow with article input
- first step uses raw idea
- approval approve resumes same run
- checkpoint resolution resumes same workflow
- provider missing blocks execution
- migrated prompts are used by agent specs

### E2E / UI 验收

- 在 Dashboard 输入文章 idea 并创建 workflow
- 在 Workflow Detail 点击 `Run Next Step`
- 页面显示生成的 artifact 正文
- Approval Center approve 后 workflow 继续执行
- Workflow Detail 能处理 workflow checkpoint
- workflow completed 后页面显示 `final.md`

## Implementation Acceptance

- 用户能在 UI 输入文章想法并创建 workflow
- 用户能从 UI 推进至少第一步，并看到 `intent.md` 正文
- provider 未配置时，UI 明确提示并阻止假推进
- approval approve 后同一 run 能恢复执行
- 旧版 agent prompt 文本已直接复制进 Python 版，并被 agent spec 读取
- Workflow Detail 能展示 artifact 正文，而不是只展示文件名
- workflow checkpoint 能在 UI 中处理

## Validator Checklist

- 旧版 `workflow-spec.yaml` 的核心 artifact / actor / gate 是否直接复制并进入 Python 版契约
- 创建 workflow 是否真正保存了文章需求，而不是只保存 slug
- 首次 step 是否把 raw idea 传入 intent agent
- provider 缺失时是否不会伪造成功执行
- approval approve 是否恢复同一 run
- UI 是否通过 service API 读取 artifact 和 checkpoint
- UI 是否显示 artifact 正文
- review fail / fact-check blocker 是否有业务 checkpoint 入口
- 测试是否至少覆盖一条真实 UI 创建和 artifact 展示路径
