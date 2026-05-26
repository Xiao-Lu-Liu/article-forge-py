# Adversarial Contract Workflow Technical Plan

> 状态：draft for review

## Goal

把当前 `article-forge-py` 的写作链路从“写完再评审”升级为“先定义 done contract，再执行，再由独立 evaluator 按结构化标准评估”的 harness。

目标不是照搬前端应用的 Playwright 验证，而是吸收长时运行 agent harness 中适合写作场景的部分：

1. planner / contract_validator / writer / reviewer / fact_checker 使用清晰角色边界。
2. 关键交接通过文件系统中的结构化 artifact 完成。
3. contract_validator 自动检查 plan 和 contract 是否可执行。
4. 人确认 plan 终稿后，writer / reviewer / fact_checker 进入自动循环。
5. reviewer 和 fact_checker 不依赖自评，按 contract 和 evidence 评估。
6. review / fact 失败项结构化输出，驱动定点 rewrite。
7. review / fact 阶段允许使用不同模型。

## Background

当前工程已经具备几项基础能力：

1. `ArticleWorkflowRun` 持久化 stage、round、artifact index、run history。
2. `ArticleOrchestrator` 基于 stage 和 artifact 决定下一步。
3. review fail 和 medium/high fact risk 已经可以自动回到下一轮 plan。
4. `SkillService` 已支持按 workflow stage 注入 skill prompt。
5. runtime 有事件、approval、session、run history，可以追踪执行证据。

缺口在于：

1. reviewer / fact_checker 仍主要在“结果后判断”，缺少构建前的 done contract。
2. review/fact 输出虽然能解析 pass/risk，但失败项还不够结构化，无法稳定驱动定点 rewrite。
3. planner 不一定和 evaluator 先协商“这轮到底怎样算完成”。
4. review/fact 是否使用更适合评估的模型，目前还没有 workflow 级配置。
5. plan 终稿确认和 plan/contract 自动校验的边界尚未显式建模。

## Non-Goals

1. 不引入通用多 agent 团队通信框架。
2. 不做远程 skill marketplace。
3. 不要求所有阶段都多模型混跑。
4. 不把写作 workflow 改造成前端应用测试 harness。
5. 不强制所有旧 artifact 迁移到新格式，允许兼容读取。

## Core Concepts

### Contract-First

在 writer 写 draft 之前，planner 生成 `contract-v{round}.json`。该 contract 是本轮 writer 和 reviewer/fact_checker 的共同验收标准。

contract 来源：

1. `intent.md`
2. `research.md`
3. `brief.md`
4. 上一轮 `review-v{round-1}.md`
5. 上一轮 `fact-check-v{round-1}.md`

### Plan Validation Before Human Approval

planner 输出 `plan-v{round}.md` 和 `contract-v{round}.json` 后，先由 `contract_validator` 自动校验。

contract_validator 检查：

1. plan 是否覆盖 intent。
2. plan 是否基于 research。
3. contract 是否具体、可测试、可被 reviewer/fact_checker 使用。
4. source requirements 是否足够支撑主要论点。
5. rewrite targets 是否来自上一轮结构化失败项。

contract_validator 通过后，workflow 进入 `WAITING_CHECKPOINT`，由人确认 plan 终稿。人确认后，才进入 writer/reviewer/fact_checker 自动区。

contract_validator 不通过时自动 replan，但必须有上限。建议 `max_plan_validation_rounds = 2`，且不占用正文 rewrite 的 `round`。

### Independent Evaluator

reviewer 和 fact_checker 是独立 evaluator，不能把 writer 的自述当作通过依据。

reviewer 评估：

1. 是否满足 contract。
2. 是否解决上一轮失败项。
3. 结构、读者定位、论证完整性是否达标。

fact_checker 评估：

1. 每个事实声明是否有来源。
2. 来源是否是一手或可信二手。
3. 高风险/时效性断言是否被标注或降级。

### Structured Failure Items

review/fact 输出必须包含结构化失败项。orchestrator 不依赖自然语言标题判断是否重写。

失败项用于下一轮 planner 生成 rewrite plan，而不是整稿随机重写。

### Two-Model Routing

第一版先支持两个模型角色，而不是一开始把每个 stage 都独立配置。

1. `generation_model`: 用于 planner / writer / finalizer。
2. `evaluation_model`: 用于 contract_validator / reviewer / fact_checker。

这样可以先解决“自写自评”和“检测模型更严格”的核心问题，同时保持配置简单。

后续可以增加 stage-level override；具体 stage 配置优先级高于模型角色默认值。

## Artifact Design

新增 artifact 类型：

1. `contract`: `articles/{slug}/contract-v{round}.json`
2. `plan_validation`: `articles/{slug}/plan-validation-v{plan_validation_round}.md`
3. `review_structured`: 可嵌入 `review-v{round}.md` 的 JSON block，或后续独立为 `review-v{round}.json`
4. `fact_check_structured`: 可嵌入 `fact-check-v{round}.md` 的 JSON block，或后续独立为 `fact-check-v{round}.json`

MVP 建议：

1. `contract-v{round}.json` 使用独立 JSON 文件。
2. `plan-validation-v{n}.md` 保留 Markdown，但必须包含 fenced JSON block。
3. `review-v{round}.md` 和 `fact-check-v{round}.md` 保留 Markdown，但必须包含 fenced JSON block。
4. `ArticleStore` 增加结构化读取方法，兼容旧 Markdown 解析。

## Contract Schema

```json
{
  "contract_version": "article_contract_v1",
  "workflow_run_id": "string",
  "slug": "string",
  "round": 1,
  "article_goal": "string",
  "audience": "string",
  "must_cover": [
    {
      "id": "C1",
      "description": "string",
      "source_refs": ["research:S1"],
      "priority": "must"
    }
  ],
  "must_not_do": [
    {
      "id": "N1",
      "description": "string"
    }
  ],
  "evidence_requirements": [
    {
      "id": "E1",
      "claim_area": "string",
      "required_source_level": "primary|reliable_secondary|any"
    }
  ],
  "quality_rubric": [
    {
      "id": "Q1",
      "criterion": "string",
      "pass_condition": "string",
      "weight": 1
    }
  ],
  "rewrite_targets": [
    {
      "from_round": 1,
      "failure_id": "R1",
      "instruction": "string"
    }
  ]
}
```

## Plan Validation Structured Block

```json
{
  "plan_validation_version": "plan_validation_result_v1",
  "contract_id": "contract-v1.json",
  "verdict": "PASS",
  "failed_items": [
    {
      "id": "PV1",
      "severity": "high",
      "reason": "string",
      "replan_instruction": "string"
    }
  ]
}
```

Rules:

1. `verdict=PASS` 才能进入 human approve plan。
2. `verdict=FAIL` 且未达 `max_plan_validation_rounds` 时自动 replan。
3. `insufficient_sources`、`unclear_intent`、`conflicting_requirements` 可以直接 block 给人处理。

## Review Structured Block

```json
{
  "review_version": "review_result_v1",
  "contract_id": "contract-v1.json",
  "verdict": "PASS",
  "score": 82,
  "suggested_rewrite": false,
  "failed_items": [
    {
      "id": "R1",
      "contract_item_id": "C1",
      "severity": "medium",
      "reason": "string",
      "rewrite_instruction": "string"
    }
  ]
}
```

Rules:

1. `verdict=PASS` requires no `high` severity failed items.
2. `score` below pass threshold means fail, even if prose says pass.
3. `suggested_rewrite=true` does not block by itself unless failed items require rewrite.

## Fact-Check Structured Block

```json
{
  "fact_check_version": "fact_check_result_v1",
  "contract_id": "contract-v1.json",
  "risk_level": "low",
  "required_rewrite": false,
  "checked_claims": [
    {
      "id": "F1",
      "claim": "string",
      "source_refs": ["research:S1"],
      "risk": "low",
      "action": "keep"
    }
  ],
  "failed_items": [
    {
      "id": "F2",
      "claim": "string",
      "risk": "high",
      "reason": "string",
      "rewrite_instruction": "string"
    }
  ]
}
```

Rules:

1. `risk_level=low` 才能进入 finalizer。
2. `required_rewrite=true` 且 round 未达上限时，进入 planner。
3. 到达 max rounds 后仍有 high risk，workflow block。

## Stage Flow

```mermaid
flowchart TD
  A["intent_ready"] --> B["researcher writes research.md"]
  B --> C["planner writes brief.md + plan-vN.md + contract-vN.json"]
  C --> V["contract_validator writes plan-validation-vK.md"]
  V -->|FAIL within validation limit| C
  V -->|FAIL requires human| X["blocked or waiting human"]
  V -->|PASS| P["human approves plan final"]
  P --> D["writer writes draft-vN.md against contract"]
  D --> E["reviewer evaluates draft against contract"]
  E -->|PASS| F["fact_checker evaluates claims against contract + research"]
  E -->|FAIL with failed_items| G["planner creates rewrite plan for failed_items"]
  G --> C
  F -->|low risk| H["finalizer writes final.md"]
  F -->|medium/high or required_rewrite| G
  H --> I["completed"]
```

## Runtime Changes

### Article Spec

Update `app/workflows/article/spec.py`:

1. Add `contract` artifact pattern.
2. Mark `contract` as versioned.
3. Add `plan_validation` artifact pattern.
4. Add `contract` to planner required artifacts.
5. Add `plan_validation` to contract_validator required artifacts.
6. Add `contract_validator` actor.
7. Add structured output expectations for contract_validator/reviewer/fact_checker.

### Article Store

Update `app/storage/article_store.py`:

1. Add `contract` artifact path support.
2. Add `read_contract(slug, round)`.
3. Add `read_plan_validation_result(slug, validation_round)` returning structured verdict.
4. Add `read_review_result(slug, round)` returning structured verdict.
5. Add `read_fact_check_result(slug, round)` returning structured risk.
6. Keep existing Markdown parsers as compatibility fallback.

### Orchestrator

Update `app/workflows/article/orchestrator.py`:

1. Before writer runs, require `contract-v{round}.json`.
2. After planner writes plan/contract, run contract_validator.
3. If contract_validator passes, create human checkpoint for plan approval.
4. If contract_validator fails within validation limit, route back to planner for replan.
5. After human approves plan, enter writer/reviewer/fact_checker automatic loop.
6. `_decide_after_review` reads structured review result first.
7. `_decide_after_fact_check` reads structured fact-check result first.
8. On failed items, route to planner with rewrite targets in context.
9. Emit events with failure item IDs.

### Prompt Construction

Update agent prompt assembly:

1. planner prompt includes prior failed items and must write contract.
2. contract_validator prompt includes plan, contract, intent, and research, and must output structured block.
3. writer prompt includes current contract.
4. reviewer prompt includes current contract and must output structured block.
5. fact_checker prompt includes current contract, research sources, and must output structured block.

This composes with the existing `SkillService`; skill guidance remains additive.

## Model Routing

第一版支持从配置文件读取两个模型角色：

```env
AFPY_GENERATION_LLM_BASE_URL=...
AFPY_GENERATION_LLM_API_KEY=...
AFPY_GENERATION_LLM_MODEL=...

AFPY_EVALUATION_LLM_BASE_URL=...
AFPY_EVALUATION_LLM_API_KEY=...
AFPY_EVALUATION_LLM_MODEL=...
```

默认映射：

```text
generation_model:
  planner
  writer
  finalizer

evaluation_model:
  contract_validator
  reviewer
  fact_checker
```

可选 workflow 级覆盖：

```json
{
  "workflow_run_id": "string",
  "model_role_map": {
    "generation": {
      "provider": "moonshot",
      "model": "kimi-k2"
    },
    "evaluation": {
      "provider": "openai",
      "model": "gpt-4.1"
    }
  },
  "stage_model_map": {
    "reviewer": {
      "provider": "openai",
      "model": "gpt-4.1"
    },
    "fact_checker": {
      "provider": "moonshot",
      "model": "kimi-k2"
    }
  },
  "updated_at": "iso-datetime"
}
```

Implementation:

1. Add `WorkflowModelConfig` and `ModelConfigStore`.
2. Add `ModelRoutingService`.
3. Resolve model in this priority order: explicit `stage_model_map` > `model_role_map` > env role config > global default.
4. In orchestrator agent spec build path, apply model route after base agent spec and before runtime execution.
5. Emit `workflow.model.selected` with agent, role, provider, model, and fallback reason.

Fallback:

1. Missing config: use default provider/model.
2. Unknown provider: use default and emit warning event.
3. Missing key/base URL: fail fast for that model route unless fallback is explicitly enabled.
4. If only generation config exists, evaluation stages fall back to generation only when explicitly allowed; otherwise fail fast with a clear setup error.

## Observability Events

Add events:

1. `workflow.contract.generated`
2. `workflow.contract.missing`
3. `workflow.plan_validation.started`
4. `workflow.plan_validation.passed`
5. `workflow.plan_validation.failed`
6. `workflow.plan.approval_required`
7. `workflow.plan.approved`
8. `workflow.review.structured_parsed`
9. `workflow.review.failed_items_detected`
10. `workflow.fact.structured_parsed`
11. `workflow.fact.failed_items_detected`
12. `workflow.model.selected`
13. `workflow.model.fallback`

Every event should include:

1. `workflow_run_id`
2. `run_id`
3. `stage`
4. `round`
5. `agent`
6. `artifact_path` when relevant
7. `failure_item_ids` when relevant

## UI Changes

Workflow Detail should show:

1. Current contract summary for the active round.
2. Plan validation result and failed items.
3. Plan approval checkpoint when validation passes.
4. Review failed items as actionable rows.
5. Fact-check failed items as actionable rows.
6. Model used by current/latest run.
7. Whether a rewrite is contract-driven or generic.

After plan approval, do not require users to click through manual review/fact approval for normal auto-loop. Manual checkpoint remains only for:

1. insufficient sources,
2. max rounds reached,
3. unresolved intent,
4. model/tool configuration failure,
5. explicit user pause.
6. plan approval after contract_validator passes.

## Tests That Pin Behavior

1. `test_planner_writes_contract_before_writer`
2. `test_contract_validator_fail_replans_without_human_checkpoint`
3. `test_contract_validator_pass_requires_human_plan_approval`
4. `test_plan_approval_enters_writer_review_fact_auto_loop`
5. `test_writer_receives_current_contract`
6. `test_review_fail_items_route_to_planner_rewrite`
7. `test_review_pass_routes_to_fact_checker`
8. `test_fact_high_risk_routes_to_planner_until_max_rounds`
9. `test_fact_low_risk_routes_to_finalizer`
10. `test_legacy_review_markdown_parser_still_supported`
11. `test_generation_role_model_applies_to_planner_writer_finalizer`
12. `test_evaluation_role_model_applies_to_contract_validator_reviewer_fact_checker`
13. `test_stage_model_override_takes_precedence_over_role_model`
14. `test_model_override_missing_provider_emits_fallback_event`

## Rollout Plan

### Phase 1: Structured Contract MVP

1. Add `contract` artifact support.
2. Planner writes `contract-v{round}.json`.
3. Add contract_validator actor and `plan-validation-v{n}.md`.
4. Contract validator fail automatically replans within limit.
5. Contract validator pass creates human plan approval checkpoint.
6. Writer receives contract only after plan approval.
7. Tests cover contract creation, validation, approval, and prompt injection.

### Phase 2: Structured Evaluator Output

1. Reviewer outputs structured JSON block.
2. Fact-checker outputs structured JSON block.
3. Orchestrator reads structured result before legacy parser.
4. Failed items drive planner rewrite.

### Phase 3: Two-Model Routing

1. Add workflow model config.
2. Read generation/evaluation model config from env.
3. Route planner/writer/finalizer to generation model.
4. Route contract_validator/reviewer/fact_checker to evaluation model.
5. Allow optional stage-level override.
6. Show selected model in UI and events.

### Phase 4: UI Diagnostics

1. Show contract.
2. Show failed items.
3. Show rewrite reason and model used.
4. Add clear max-round and blocked-state explanations.

## Acceptance Criteria

1. A workflow cannot run writer for round N unless `contract-vN.json` exists.
2. A workflow cannot run writer until contract_validator passes and the user approves the plan.
3. Contract validator failure automatically returns to planner until validation limit.
4. After plan approval, writer/reviewer/fact_checker run without human checkpoints unless blocked by defined exceptions.
5. Review/fact decisions prefer structured fields over prose.
6. Failed review/fact items are carried into the next planner step.
7. Generation stages and evaluation stages can use different models without changing global `AFPY_LLM_BASE_URL`.
8. Stage-level model override takes precedence over generation/evaluation role config.
9. Existing workflows without model/skill/contract config still run through compatibility fallback.
10. UI can explain why replan/rewrite happened and which failed items caused it.
11. Focused unit and integration tests pass.

## Implementation Notes

1. Keep `contract-v{round}.json` small and deterministic; do not let it become a second article draft.
2. Use JSON parsing for contract and evaluator blocks; avoid regex except to locate fenced JSON compatibility blocks.
3. Treat contract as the evaluator's source of truth, not the planner prose.
4. Keep max-round behavior explicit: automatic rewrite within limit, block with actionable reason at limit.
5. Model routing should compose with stage skills, not replace them.
6. Keep plan validation rounds separate from article rewrite rounds.
7. Human approval confirms the plan direction, not every downstream review/fact iteration.
