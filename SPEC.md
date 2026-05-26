# Article Forge Python Runtime 重构规格说明书

> 当前版本：v0.2.0-draft
> 状态：待确认

---

## 一、项目重构目标

**项目名**：Article Forge Python Runtime

**一句话说明**：一个本地运行的多 Agent 执行器，提供接近 Claude Code 的核心能力，并以内置的 Article Workflow 作为首个落地场景。

**这次重构的核心不是**：把原来的 `article-forge` 用 Python 重写一遍。

**这次重构的核心是**：先实现一个可运行的本地 Agent Runtime，再把“写文章”工作流接入这套 Runtime。

### 1.1 原项目的问题

旧版 `article-forge` 已经验证了工作流本身有价值，但它本质上依赖 Claude Code 提供的能力：

- Agent 调度：`claude --agent xxx`
- 上下文隔离：不同 agent 独立 session
- 文件系统交互：agent 读取输入并写回产物
- 人工检查点：命令执行、文件写入、联网等需要用户授权

因此，旧版项目不是一个完整的独立产品，而是一套“跑在 Claude Code 上的工作流定义”。

### 1.2 新项目目标

`article-forge-py` 需要同时完成两层能力：

1. **Runtime Core**
   提供通用的本地多 Agent 执行能力。
2. **Article Workflow**
   将文章写作流程实现为 Runtime 上的一个内置 workflow。

### 1.3 非目标

以下内容不属于 v0.2 MVP：

- 分布式多机调度
- 多用户协作与权限体系
- 沙箱级别的操作系统隔离
- 完整复刻 Claude Code 的全部工具生态
- 浏览器自动化、IDE 集成、远程执行

---

## 二、设计原则

### 2.1 先做运行时，再做工作流

写作流程只是第一个场景，架构上不能让 `Article` 成为一切的中心。

### 2.2 Agent 是“独立运行单元”，不是简单 Python 类

每个 Agent Run 都要有独立上下文、输入、输出、事件流和审批状态。

### 2.3 审批是运行时能力，不是业务流程按钮

“人工审核文章内容”与“批准 agent 访问文件/执行工具”是两类不同的 checkpoint，必须分开建模。

### 2.4 文件系统既保存业务产物，也保存运行证据

除了 `draft.md` 这类业务文件，还必须落盘保存 session、event log、approval、run metadata。

### 2.5 优先可恢复、可审计、可调试

本地 Agent Runtime 最先要解决的，是“出问题后能知道发生了什么，并且能继续跑”。

---

## 三、产品范围

### 3.1 Runtime Core 能力范围

MVP 必须覆盖以下能力：

- Agent 注册与调度
- 独立 Session / Run 管理
- 文件系统工具读写
- 人工审批弹窗
- 事件日志与运行恢复
- 本地 UI 查看与推进

### 3.2 Article Workflow 能力范围

MVP 内置一个文章工作流，包含以下角色：

- Intent Clarifier
- Researcher
- Planner
- Writer
- Reviewer
- Fact Checker
- Orchestrator

---

## 四、总体架构

### 4.1 两层架构

```text
+-------------------------------------------------------------+
|                     Article Forge UI                        |
|         Streamlit pages + approval dialogs + run views      |
+-------------------------------------------------------------+
|                    Workflow Layer                           |
|   article workflow / stage rules / artifact contracts       |
+-------------------------------------------------------------+
|                    Runtime Core                             |
| session manager / run engine / tool router / approvals      |
| workspace manager / event store / state store               |
+-------------------------------------------------------------+
|                LLM Provider Adapters                        |
|       OpenAI-compatible / Kimi / MiniMax / others           |
+-------------------------------------------------------------+
|                Local Filesystem + OS APIs                   |
+-------------------------------------------------------------+
```

### 4.2 核心模块

| 模块 | 责任 |
|------|------|
| `runtime/registry.py` | 注册 AgentSpec 与 WorkflowSpec |
| `runtime/session_manager.py` | 管理独立 session 生命周期 |
| `runtime/run_engine.py` | 执行 run，驱动步骤推进 |
| `runtime/tool_router.py` | 工具调用分发与权限检查 |
| `runtime/approval_service.py` | 审批请求、授权结果、恢复执行 |
| `runtime/workspace_manager.py` | 分配工作目录与可访问路径 |
| `runtime/event_store.py` | 落盘事件日志 |
| `runtime/state_store.py` | 落盘 run/session/workflow 状态 |
| `workflows/article/` | 文章工作流定义与阶段规则 |
| `ui/` | Dashboard、Workflow Detail、Run Detail、Settings |

---

## 五、Runtime Core 设计

### 5.1 核心概念

#### Agent

一个可被调度的能力单元，包含：

- system prompt / role prompt
- 允许使用的工具集合
- 默认模型配置
- 输出契约

#### Session

一个逻辑上的上下文容器，对应“独立会话”概念。Session 持有：

- 初始上下文
- 消息历史
- 工具调用历史
- 审批历史
- 当前状态

#### Run

一次具体执行。一个 Session 可以包含多个 Run，例如：

- 第一次执行被审批阻塞
- 用户批准后恢复
- 失败后重试一次

#### WorkflowRun

一个业务级工作流实例，例如“一篇文章从 intent 到 final 的整条流程”。

### 5.2 核心对象

```python
class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    WAITING_HUMAN = "waiting_human"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SessionStatus(StrEnum):
    IDLE = "idle"
    ACTIVE = "active"
    BLOCKED = "blocked"
    CLOSED = "closed"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED_ONCE = "approved_once"
    APPROVED_ALWAYS = "approved_always"
    DENIED = "denied"


@dataclass
class AgentSpec:
    name: str
    prompt_template: str
    allowed_tools: list[str]
    model: str
    temperature: float = 0.2


@dataclass
class Session:
    session_id: str
    agent_name: str
    workflow_run_id: str | None
    state_path: Path
    message_count: int
    status: SessionStatus
    created_at: datetime
    updated_at: datetime


@dataclass
class Run:
    run_id: str
    session_id: str
    agent_name: str
    status: RunStatus
    input_ref: str
    output_ref: str | None
    current_step: str | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime
```

### 5.3 Runtime 执行模型

一个 Agent Run 的执行过程：

1. 创建或恢复 Session
2. 组装当前输入上下文
3. 调用 LLM 生成下一步动作
4. 如果是文本回复，记录 event
5. 如果是工具调用，先进入权限检查
6. 审批通过后执行工具
7. 工具结果写回 Session
8. 重复循环直到完成、失败或等待人工输入

### 5.4 事件流模型

所有重要动作都必须事件化并持久化：

- `run.created`
- `run.started`
- `message.added`
- `tool.call.requested`
- `approval.requested`
- `approval.resolved`
- `tool.call.completed`
- `artifact.written`
- `run.blocked`
- `run.completed`
- `run.failed`

事件日志采用 `JSONL`，用于恢复与调试。

### 5.5 上下文隔离模型

上下文隔离以 Session 为边界。

每个 agent 默认只看到：

- 当前任务输入
- 被显式挂载的 artifact
- 本 Session 的消息与工具历史

默认看不到：

- 其他 agent session 历史
- orchestrator 的内部推理
- 用户在其他 run 中的中间编辑记录

如果 workflow 需要共享信息，必须通过以下显式机制之一：

- artifact 文件
- structured handoff payload
- workflow state fields

禁止通过“共享 Python 内存对象”传递隐式上下文。

---

## 六、工具与审批模型

### 6.1 工具分类

MVP 工具先做 4 类：

| 工具类 | 示例 | 是否默认需要审批 |
|--------|------|------------------|
| `fs_read` | 读取输入文件 | 否，限制在允许路径内 |
| `fs_write` | 写入产物文件 | 是 |
| `web_search` | 搜索公开网页 | 是 |
| `human_input` | 请求用户决定 | 否 |

后续可扩展：

- `shell_exec`
- `browser_use`
- `python_exec`

### 6.2 审批请求模型

```python
class ApprovalScope(StrEnum):
    FS_WRITE = "fs_write"
    WEB_SEARCH = "web_search"
    SHELL_EXEC = "shell_exec"


@dataclass
class ApprovalRequest:
    approval_id: str
    run_id: str
    session_id: str
    scope: ApprovalScope
    title: str
    reason: str
    payload: dict[str, Any]
    status: ApprovalStatus
    created_at: datetime
    resolved_at: datetime | None = None
```

### 6.3 审批交互规则

审批弹窗需要提供：

- 本次操作是什么
- 为什么需要它
- 将访问哪些路径或网络资源
- 用户选项：`允许一次` / `始终允许` / `拒绝`

如果用户拒绝：

- 当前 Run 进入 `FAILED` 或 `WAITING_HUMAN`
- Workflow 可选择改道、重试或人工接管

### 6.4 文件系统边界

每个 Run 都有自己的工作目录与访问白名单。

MVP 约束：

- 只允许访问当前 workflow 挂载的文章目录
- 模板目录只读
- Runtime 自己的 state/event 目录只允许 Runtime 写
- 不允许任意遍历用户主目录

---

## 七、存储与目录结构

### 7.1 顶层目录

```text
~/article-forge-py/
├── config/
│   └── config.yaml
├── runtime/
│   ├── sessions/
│   │   └── {session_id}/
│   │       ├── session.json
│   │       ├── messages.jsonl
│   │       └── tool_calls.jsonl
│   ├── runs/
│   │   └── {run_id}/
│   │       ├── run.json
│   │       ├── events.jsonl
│   │       └── output.json
│   ├── approvals/
│   │   └── {approval_id}.json
│   └── workflows/
│       └── {workflow_run_id}.json
├── workspaces/
│   └── {workflow_run_id}/
│       └── mounted article files...
├── templates/
└── articles/
    └── {slug}/
        ├── article.json
        ├── intent.md
        ├── research.md
        ├── brief.md
        ├── plan-v1.md
        ├── draft-v1.md
        ├── review-v1.md
        ├── fact-check.md
        └── final.md
```

### 7.2 为什么要分开

- `articles/` 保存业务产物
- `runtime/sessions/` 保存上下文隔离证据
- `runtime/runs/` 保存执行过程
- `runtime/approvals/` 保存授权历史
- `workspaces/` 保存临时挂载与运行副本

这样设计后，业务文件与运行时证据不会混在一起。

---

## 八、LLM 抽象设计

### 8.1 设计目标

LLM 抽象不能只停留在 `complete(prompt) -> str`，而要支持：

- 多轮消息
- 工具调用意图
- 结构化输出
- 流式事件
- 运行恢复

### 8.2 接口定义

```python
@dataclass
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    name: str | None = None


@dataclass
class ToolCall:
    call_id: str
    tool_name: str
    arguments: dict[str, Any]


@dataclass
class ModelTurnResult:
    assistant_message: str | None
    tool_calls: list[ToolCall]
    stop_reason: Literal["completed", "tool_call", "needs_human", "error"]


class LLMProvider(ABC):
    @abstractmethod
    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str,
    ) -> ModelTurnResult:
        pass
```

### 8.3 Provider 范围

MVP 只保证 OpenAI-compatible provider 跑通，优先：

- Kimi
- MiniMax

后续如果要接更多模型，只扩 provider adapter，不改 Runtime 主流程。

### 8.4 配置方式

LLM provider 凭证支持两种配置方式，按优先级从高到低：

1. **显式环境变量**：`AFPY_LLM_API_KEY` 等（适用于生产环境）
2. **`.env` 文件**：项目根目录的 `.env` 文件（适用于本地开发）

`.env` 文件由 `python-dotenv` 加载，必须将 `.env` 本身排除在 git 提交之外（`.gitignore` 已配置）。

支持的配置变量：

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `AFPY_LLM_PROVIDER` | `openai` | 提供商名称 |
| `AFPY_LLM_BASE_URL` | `https://api.openai.com/v1` | API 端点 |
| `AFPY_LLM_API_KEY` | *(空)* | **必须设置** |
| `AFPY_LLM_MODEL` | `gpt-4o` | 模型名称 |
| `AFPY_RUNTIME_BASE` | `runtime` | 运行时根目录 |

---

## 九、Article Workflow 设计

### 9.1 文章工作流定位

Article Workflow 是一个运行在 Runtime Core 之上的 workflow，不再直接负责 session、审批、工具路由。

它只定义：

- 角色
- 输入输出
- 阶段规则
- 人工内容审核点

### 9.2 Stage 枚举

```python
class ArticleStage(StrEnum):
    IDEA_RECEIVED = "idea_received"
    INTENT_READY = "intent_ready"
    RESEARCH_READY = "research_ready"
    BRIEF_READY = "brief_ready"
    PLAN_READY = "plan_ready"
    DRAFT_READY = "draft_ready"
    REVIEW_READY = "review_ready"
    FACT_CHECK_READY = "fact_check_ready"
    FINAL_READY = "final_ready"
```

### 9.3 WorkflowRun 数据结构

```python
@dataclass
class ArticleWorkflowRun:
    workflow_run_id: str
    slug: str
    stage: ArticleStage
    round: int
    max_rounds: int
    current_agent: str | None
    latest_run_id: str | None
    blockers: list[str]
    human_decisions: dict[str, str]
    created_at: datetime
    updated_at: datetime
```

### 9.4 Agent 职责

| Agent | 输入 | 输出 | 说明 |
|------|------|------|------|
| Orchestrator | workflow state + article artifacts | next action | 只负责推进与摘要 |
| Intent Clarifier | user request | `intent.md` | 澄清目标与角度 |
| Researcher | `intent.md` | `research.md` | 搜集资料并标注可信度 |
| Planner | `intent.md`, `research.md` | `brief.md`, `plan-vN.md`, `contract-vN.json` | 形成 brief、计划与合同 |
| Contract Validator | `plan-vN.md`, `contract-vN.json`, `intent.md`, `research.md` | `plan-validation-vK.md` | 验证计划与合同是否可执行 |
| Writer | `brief.md`, `plan-vN.md`, `contract-vN.json` | `draft-vN.md` | 按合同写稿 |
| Reviewer | `draft-vN.md`, `contract-vN.json` | `review-vN.md` (含结构化 JSON) | 按合同评审，输出结构化失败项 |
| Fact Checker | `draft-vN.md`, `contract-vN.json`, `research.md` | `fact-check-vN.md` (含结构化 JSON) | 按合同核验事实，输出结构化风险项 |
| Finalizer | `draft-vN.md`, `fact-check-vN.md` | `final.md` | 生成定稿 |

### 9.5 状态流转

```text
IDEA_RECEIVED
  -> INTENT_READY
  -> RESEARCH_READY
  -> BRIEF_READY
  -> PLAN_READY
    -> contract_validator writes plan-validation-vK.md
    -> PASS: human approves plan
    -> FAIL within limit: replan
    -> FAIL at limit: block
  -> DRAFT_READY (after plan approval)
  -> REVIEW_READY
    -> PASS: FACT_CHECK_READY
    -> FAIL with room: PLAN_READY (round += 1)
    -> FAIL at max rounds: block
  -> FACT_CHECK_READY
    -> low risk: FINAL_READY
    -> medium/high risk with room: PLAN_READY (round += 1)
    -> medium/high risk at max rounds: block
  -> FINAL_READY
  -> completed
```

### 9.6 两类 checkpoint

#### A. Runtime Checkpoint

由工具权限触发，例如：

- Researcher 请求联网搜索
- Writer 请求写入 `draft-v1.md`

这是运行时审批。

#### B. Workflow Checkpoint

由业务规则触发，例如：

- Intent 完成后，用户确认方向
- Review FAIL 后，用户决定是否继续下一轮
- Fact Check 后，用户决定是否进入 final

这是业务层人工判断。

两者必须在 UI 与状态机中分开显示。

---

## 十、UI 设计

### 10.1 页面结构

```text
Streamlit App
├── Dashboard
├── Workflow Detail
├── Run Detail
└── Settings
```

### 10.2 Dashboard

显示：

- 全部文章 workflow
- 当前 stage
- 当前 run 状态
- 是否有待审批项
- 是否有待人工决策项

### 10.3 Workflow Detail

显示：

- 文章阶段进度
- 当前轮次
- 各产物预览
- 最新 agent 输出摘要
- 下一步操作按钮

### 10.4 Run Detail

显示：

- Session 基本信息
- Run 状态
- 事件时间线
- 工具调用记录
- 错误信息

审批入口已内嵌到 Workflow Detail，避免普通用户在多个页面之间切换。
- 允许一次 / 始终允许 / 拒绝

---

## 十一、项目结构

```text
article-forge-py/
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── config.py
│   ├── runtime/
│   │   ├── __init__.py
│   │   ├── registry.py
│   │   ├── session_manager.py
│   │   ├── run_engine.py
│   │   ├── tool_router.py
│   │   ├── approval_service.py
│   │   ├── workspace_manager.py
│   │   ├── event_store.py
│   │   └── state_store.py
│   ├── llm/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── kimi.py
│   │   └── minimax.py
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── fs_read.py
│   │   ├── fs_write.py
│   │   ├── web_search.py
│   │   └── human_input.py
│   ├── workflows/
│   │   ├── __init__.py
│   │   └── article/
│   │       ├── __init__.py
│   │       ├── models.py
│   │       ├── stages.py
│   │       ├── orchestrator.py
│   │       └── agents/
│   │           ├── __init__.py
│   │           ├── intent_clarifier.py
│   │           ├── researcher.py
│   │           ├── planner.py
│   │           ├── writer.py
│   │           ├── reviewer.py
│   │           └── fact_checker.py
│   ├── storage/
│   │   ├── __init__.py
│   │   ├── article_store.py
│   │   ├── runtime_store.py
│   │   └── template_loader.py
│   └── ui/
│       ├── __init__.py
│       ├── dashboard.py
│       ├── workflow_detail.py
│       ├── run_detail.py
│       └── settings.py
├── templates/
├── tests/
│   ├── unit/
│   ├── integration/
│   └── e2e/
├── docs/
├── pyproject.toml
├── SPEC.md
└── README.md
```

---

## 十二、测试设计

### 12.1 测试分层

| 层级 | 目标 |
|------|------|
| Unit | 单模块行为正确 |
| Integration | Runtime 组件协同正确 |
| E2E | 真实 workflow 可推进 |

### 12.2 MVP 必测场景

#### Runtime Core

- 创建 session 并启动 run
- 工具调用触发审批
- 审批通过后恢复执行
- 审批拒绝后 run 正确阻塞
- event log 可用于恢复
- session 互相隔离，不串上下文

#### Article Workflow

- 从 `NOT_STARTED` 推进到 `INTENT_READY`
- research 触发 `web_search` 审批
- writer 写稿触发 `fs_write` 审批
- review fail 后进入下一轮
- fact check 后发现阻塞项，不能直接 publish

### 12.3 覆盖率目标

| 模块 | 目标覆盖率 |
|------|-----------|
| `runtime/*` | 85%+ |
| `storage/*` | 85%+ |
| `workflows/article/*` | 80%+ |
| 整体 | 75%+ |

---

## 十三、CLI 与 UI 边界

MVP 同时提供 CLI 与 Streamlit UI，但以 Runtime API 为唯一真实实现。

### 13.1 CLI 只做薄封装

```bash
afpy workflow create my-article
afpy workflow status my-article
afpy workflow next my-article
afpy run inspect <run_id>
afpy approval list
afpy approval approve <approval_id> --once
```

CLI 不直接操纵文件，而是调用 Runtime / Workflow service。

### 13.2 UI 只做可视化与交互

UI 不能拥有独立业务逻辑，避免 CLI 与 UI 行为不一致。

---

## 十四、错误处理与恢复

### 14.1 错误类型

| 错误类型 | 说明 | 处理方式 |
|---------|------|---------|
| `ProviderError` | LLM API 失败 | 重试 + 记录事件 |
| `ToolExecutionError` | 工具执行失败 | 记录事件并阻塞 |
| `ApprovalDeniedError` | 用户拒绝授权 | 转入等待人工或失败 |
| `ArtifactValidationError` | 产物结构不符合约定 | 标记 workflow blocker |
| `SessionRecoveryError` | 恢复状态损坏 | 提供人工修复入口 |

### 14.2 恢复策略

- Run 在 `WAITING_APPROVAL` 时可恢复
- Run 在 `FAILED` 时可重试
- Workflow 在 `BLOCKED` 时可人工编辑产物后继续
- 所有恢复动作都必须写事件日志

---

## 十五、实现优先级

### 阶段一：Runtime MVP

1. 配置管理
2. Session / Run 数据模型
3. Event Store / State Store
4. Tool Router
5. Approval Service
6. OpenAI-compatible LLM Provider

### 阶段二：Article Workflow MVP

7. Article Store
8. Intent / Research / Planner / Writer / Reviewer / Fact Checker
9. Article 状态流转
10. Workflow checkpoint 处理

### 阶段三：交互层

11. Streamlit Dashboard
12. Run Detail
13. CLI 薄封装

### 阶段四：验证与完善

15. Integration 测试
16. E2E 测试
17. 文档与示例 workflow

---

## 十六、待确认事项

- [ ] MVP 是否只支持单用户本地运行？
- [ ] `web_search` 是直接接 provider 内置搜索，还是先做外部可替换接口？
- [ ] `fs_write` 的“始终允许”粒度按 `tool`、`directory` 还是 `workflow` 生效？
- [ ] Writer 是否也必须走独立 Session，还是保留“主编辑区 + Agent 辅助”模式？
- [ ] Article Workflow 是否固定内置，还是从一开始就支持 YAML/JSON workflow spec 加载？

---

## 十七、当前结论

本项目从这一版规格开始，正式改为：

**“Agent Runtime 优先，Article Workflow 作为首个内置场景。”**

只有先补齐以下基础能力，`article-forge-py` 才能真正摆脱对 Claude Code 的结构性依赖：

- Agent 调度
- Session 隔离
- 工具调用
- 权限审批
- 运行恢复
- 产物与事件双重存储

*本文档状态：待确认。确认后按 Runtime Core -> Article Workflow -> UI 的顺序开始实现。*
