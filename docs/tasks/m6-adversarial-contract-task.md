---
task_id: M6-TASK-001
milestone: M6
title: Adversarial Contract Workflow Implementation
status: completed
pre_implementation_gate: full
in_scope_files:
  - app/workflows/article/spec.py
  - app/workflows/article/models.py
  - app/workflows/article/stages.py
  - app/workflows/article/orchestrator.py
  - app/storage/article_store.py
  - app/workflows/article/checkpoint.py
  - app/validation/parsers.py
  - app/validation/contracts.py
planned_tests:
  - test_planner_writes_contract_before_writer
  - test_contract_validator_fail_replans_without_human_checkpoint
  - test_contract_validator_pass_requires_human_plan_approval
  - test_plan_approval_enters_writer_review_fact_auto_loop
  - test_writer_receives_current_contract
  - test_review_fail_items_route_to_planner_rewrite
  - test_review_pass_routes_to_fact_checker
  - test_fact_high_risk_routes_to_planner_until_max_rounds
  - test_fact_low_risk_routes_to_finalizer
  - test_legacy_review_markdown_parser_still_supported
  - test_generation_role_model_applies_to_planner_writer_finalizer
  - test_evaluation_role_model_applies_to_contract_validator_reviewer_fact_checker
  - test_stage_model_override_takes_precedence_over_role_model
  - test_model_override_missing_provider_emits_fallback_event
---

# Task Artifact: M6 Adversarial Contract Workflow

## Goal

Implement the adversarial contract workflow harness as defined in
`docs/design/adversarial-contract-workflow-technical-plan.md`:

1. Contract-first: planner writes `contract-v{round}.json` before writer runs.
2. Plan validation: `contract_validator` auto-checks plan/contract before human approval.
3. Independent evaluator: reviewer/fact_checker output structured JSON blocks.
4. Structured failure items drive rewrite targets instead of generic retry.
5. Two-model routing: generation vs evaluation model roles.

## Related Design Contracts

- `docs/design/adversarial-contract-workflow-technical-plan.md`
- Phase 1: Structured Contract MVP
- Phase 2: Structured Evaluator Output
- Phase 3: Two-Model Routing
- Phase 4: UI Diagnostics

## Planned Tests

See `planned_tests` in YAML frontmatter. Each must exist as a skeleton stub
before production code is written.

## Design Notes

- Keep plan validation rounds separate from article rewrite rounds.
- Contract is the evaluator's source of truth, not planner prose.
- Structured JSON blocks are embedded in Markdown artifacts for compatibility.
- Model routing composes with stage skills, not replaces them.
- Human approval confirms plan direction, not every downstream review/fact iteration.
