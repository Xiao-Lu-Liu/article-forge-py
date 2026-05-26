# Stage-Based Skills Integration Technical Plan

## Goal
Enable users to bind different skills to different writing stages in `article-forge-py` using a `stage -> skill` mapping. At runtime, the mapped skill instructions are injected into stage prompts. If skill resolution fails, fallback to default prompts.

## Scope
1. Supported stages: `intent_clarifier`, `planner`, `writer`, `reviewer`, `fact_checker`.
2. One skill per stage.
3. Local skill source only (parse local `SKILL.md`).
4. No auto-install and no multi-skill orchestration in MVP.

## Non-Goals
1. Full Codex Skills ecosystem compatibility.
2. Skill dependency/version conflict resolution.
3. Remote marketplace fetch.

## Architecture
1. `SkillRegistry`: scans and indexes available local skills.
2. `WorkflowSkillConfig`: persists per-workflow stage-skill bindings.
3. `PromptComposer`: composes final stage prompt by layering skill guidance on top of base agent prompt.
4. `SkillGuard`: validates availability and stage compatibility; on failure logs event and falls back.

## Data Models
1. `SkillMeta`
- `skill_id: str`
- `name: str`
- `path: str`
- `summary: str`
- `allowed_stages: list[str]` (optional, default all)
- `version: str | None`

2. `WorkflowSkillConfig`
- `workflow_run_id: str`
- `stage_skill_map: dict[str, str]` (`stage -> skill_id`)
- `updated_at: datetime`

3. `SkillResolutionResult`
- `resolved: bool`
- `skill_id: str | None`
- `skill_prompt: str | None`
- `fallback_reason: str | None`

## Storage
1. Config file path: `runtime/workflows/skill_configs/{workflow_id}.json`.
2. Optional index: `runtime/workflows/skill_configs/index.json`.
3. Read failure behavior: treat as empty config (default behavior unchanged).

## Runtime Injection Flow
1. Workflow step starts.
2. `orchestrator._build_agent_spec(agent_name, ...)` runs.
3. Resolve current stage and actor.
4. Lookup `WorkflowSkillConfig` for current workflow/stage.
5. If mapped skill exists and resolves:
- read `SKILL.md` instruction payload,
- inject via `PromptComposer` under `Skill Instructions` section.
6. If resolution fails:
- emit `workflow.skill.resolve_failed`,
- fallback to original base prompt.

## Prompt Injection Strategy
1. Base agent prompt remains authoritative.
2. Skill prompt is additive guidance only and cannot override safety/approval/runtime constraints.
3. Suggested injected sections:
- `Skill Context`
- `When to apply`
- `Execution checklist`
- `Output constraints`

## UI Plan
1. Show available skills from `SkillRegistry`.
2. Provide one selector per stage (`None` + skill list).
3. Persist to `WorkflowSkillConfig`.
4. Show active skill for current stage in workflow detail.
5. Show warning when skill resolution fails and fallback is used.

## Validation and Fallback
1. Missing skill file: fallback.
2. Parse failure: fallback.
3. Stage incompatibility: fallback.
4. Prompt too long: truncate skill section and emit warning.
5. Fallback must never block workflow execution.

## Observability Events
1. `workflow.skill.bound` (config saved)
2. `workflow.skill.applied` (skill applied at runtime)
3. `workflow.skill.resolve_failed` (resolution error)
4. `workflow.skill.fallback` (fallback path used)

## Testing Plan
1. Unit tests
- `SkillRegistry` parsing of `SKILL.md`.
- `WorkflowSkillConfig` read/write.
- `PromptComposer` merge order and conflict rules.

2. Integration tests
- Binding `planner -> brainstorming` injects expected skill text.
- Missing skill falls back and workflow remains runnable.

3. E2E (mock provider)
- Full `intent -> research -> planner` flow verifies stage-specific prompt changes.

## Compatibility Impact
1. No behavior change when no skill is configured.
2. Existing workflows continue to run.
3. New capability is additive and gated by config.

## Implementation Phases
1. Phase 1 (MVP)
- Local registry, `stage -> skill` config, prompt injection, fallback, baseline tests.

2. Phase 2
- Compatibility rules hardening, UI diagnostics, richer runtime logs.

3. Phase 3 (Optional)
- Multi-skill orchestration, versioning, remote sources.
