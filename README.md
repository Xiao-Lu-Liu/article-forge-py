# Article Forge Py

本项目是一个本地多 Agent 写作工作流，用于把一个文章想法推进为可评审、可事实核验、可定稿的技术文章。

工作流重点不是“一次生成完文章”，而是把写作拆成可检查的阶段：意图澄清、研究、计划、合同校验、初稿、评审、事实核验、定稿。每个阶段都会生成本地 artifact，方便追踪、审批和回滚。

## 快速启动

1. 安装依赖：

```bash
uv sync
```

2. 准备环境变量：

```bash
cp .env.example .env
```

编辑 `.env`，至少配置：

```bash
AFPY_LLM_PROVIDER=openai
AFPY_LLM_BASE_URL=https://api.openai.com/v1
AFPY_LLM_API_KEY=your-api-key
AFPY_LLM_MODEL=gpt-4o
AFPY_RUNTIME_BASE=runtime
```

3. 启动 UI：

```bash
uv run streamlit run streamlit_app.py --server.port 8501
```

打开：

```text
http://localhost:8501
```

## 页面说明

- `工作台`：创建文章工作流，查看所有文章任务。
- `工作流详情`：主要操作页面。创建、推进、审批、回答问题、查看 artifact 都在这里完成。
- `高级：运行详情`：调试单次 Agent run、审批、事件日志。
- `设置`：查看模型、搜索、运行时目录，并配置工作流推进方式。

日常使用优先进入 `工作流详情`。

## 基本使用流程

1. 在 `工作台` 创建文章任务，填写文章想法、目标读者、文章类型、来源材料和约束。
2. 进入 `工作流详情`。
3. 点击 `继续到需要我处理`。
4. 系统会自动推进，直到出现以下情况之一：
   - 需要你回答智能体问题；
   - 需要审批工具写入；
   - 需要处理文章流程 checkpoint；
   - 工作流失败、阻塞或完成。
5. 根据页面提示处理审批、回答或 checkpoint 决策。
6. 在 `产物` 和 `合同与诊断` 区域查看生成内容和失败项。

## 自动或手动推进

在 `设置 -> 工作流推进` 中可以选择默认推进方式：

- `自动`：审批或评审决策后，继续推进到下一个需要人工处理的点。
- `手动`：审批或评审决策后停住，由你自己点击继续。

也可以用环境变量设置首次默认值：

```bash
AFPY_WORKFLOW_CONTINUATION_MODE=auto
```

或：

```bash
AFPY_WORKFLOW_CONTINUATION_MODE=manual
```

页面保存后，以 `runtime/settings.json` 中的配置为准。

## 写作工作流

系统内置的文章流程是：

```text
定位 -> 研究 -> 计划 -> 合同校验 -> 初稿 -> 评审 -> 事实核验 -> 定稿
```

主要 Agent：

| Agent | 产物 | 说明 |
| --- | --- | --- |
| intent_clarifier | `intent.md` | 澄清文章目标、读者和方向 |
| researcher | `research.md` | 搜索资料，分级来源，标记证据缺口 |
| planner | `brief.md`, `plan-vN.md`, `contract-vN.json` | 制定写作计划和验收合同 |
| contract_validator | `plan-validation-vN.md` | 校验计划与合同是否可执行 |
| writer | `draft-vN.md` | 根据计划和合同写稿 |
| reviewer | `review-vN.md` | 按结构、定位、合同要求评审 |
| fact_checker | `fact-check-vN.md` | 核验事实、数字和时间敏感信息 |
| finalizer | `final.md` | 生成最终稿 |

## 来源与数字规则

Researcher 的搜索优先级：

```text
论文 / 官方标准 / 技术白皮书
> 高质量开源项目与 benchmark
> Anthropic / OpenAI / Google / Meta / Microsoft / AWS 等大厂资料
> 其他博客、媒体、个人经验和二手资料
```

关键规则：

- GitHub star 只能说明采用度或关注度，不能单独证明事实正确。
- `research.md` 需要给来源分配 `S1`, `S2` 等 source id。
- 精确数字、百分比、阈值、benchmark、版本敏感声明和产品能力声明必须能映射到 source id。
- Writer 写精确数字时要加内联来源标签，例如 `[Source: research.md#S2]`。
- Reviewer 会把未标注来源的精确数字放入 `failed_items`。
- 无来源的精确数字默认删除或改成定性表达，只有能补具体来源时才允许保留。

## 运行数据位置

默认运行目录是 `runtime/`：

| 路径 | 内容 |
| --- | --- |
| `runtime/workflows/` | 工作流状态 |
| `runtime/workspace/articles/<slug>/` | 文章 artifacts |
| `runtime/runs/` | Agent run 快照 |
| `runtime/sessions/` | 会话消息 |
| `runtime/events/` | 事件日志 |
| `runtime/approvals/` | 工具审批记录 |
| `runtime/settings.json` | UI 应用设置 |

如果要使用其他目录：

```bash
AFPY_RUNTIME_BASE=/path/to/runtime
```

## 网页搜索配置

默认会根据模型配置自动推断搜索后端。也可以显式指定：

```bash
AFPY_WEB_SEARCH_BACKEND=duckduckgo
```

常见选项：

```text
duckduckgo
brave
tofu_search
kimi_builtin
kimi_formula
```

如果使用 Brave：

```bash
AFPY_WEB_SEARCH_BRAVE_API_KEY=your-brave-key
```

## 测试与校验

运行全量测试：

```bash
uv run pytest -q
```

运行实现映射校验：

```bash
uv run python scripts/check_impl_map.py --strict
```

运行验收测试意图校验：

```bash
uv run python scripts/check_acceptance_tests_follow_intent.py
```

## 常见问题

### 为什么 workflow 会停住？

通常是因为系统需要人工处理：

- `waiting_approval`：工具写入需要审批；
- `waiting_human`：Agent 需要你回答问题；
- `waiting_checkpoint`：文章流程需要你做决策；
- `blocked`：产物缺失、来源不足或达到最大轮次。

进入 `工作流详情`，看 `现在该做什么` 和 `当前任务` 即可。

### 为什么精确数字被要求删除？

如果数字没有可追溯来源，读者可能把它当成通用事实或工程基准。系统默认要求删除精确数字，改成定性表达；只有能补具体来源标签时才保留。

### UI 和状态不一致怎么办？

先刷新页面。如果仍然不一致，查看 `工作流详情` 的诊断信息和最新 run 状态。UI 应只展示服务层状态，不应自己推断工作流阶段。

