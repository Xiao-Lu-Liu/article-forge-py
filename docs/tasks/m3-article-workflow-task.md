---
task_id: M3-TASK-001
milestone: M3
title: Article Workflow MVP Implementation
status: planned
pre_implementation_gate: skip
in_scope_files:
  - app/workflows/__init__.py
  - app/workflows/article/__init__.py
  - app/workflows/article/models.py
  - app/workflows/article/stages.py
  - app/workflows/article/orchestrator.py
  - app/workflows/article/checkpoint.py
  - app/workflows/article/agents/__init__.py
  - app/workflows/article/agents/intent_clarifier.py
  - app/workflows/article/agents/researcher.py
  - app/workflows/article/agents/planner.py
  - app/workflows/article/agents/writer.py
  - app/workflows/article/agents/reviewer.py
  - app/workflows/article/agents/fact_checker.py
  - app/storage/article_store.py
  - app/storage/template_loader.py
planned_tests:
  - test_linear_stages_have_single_next_stage
  - test_review_ready_has_two_branches
  - test_final_ready_is_terminal
  - test_illegal_transitions_are_rejected
  - test_legal_transitions_are_accepted
  - test_review_fail_increments_round
  - test_other_transitions_do_not_increment_round
  - test_round_increment_allowed_within_max
  - test_round_increment_blocked_at_max
  - test_review_pass_goes_to_fact_check
  - test_review_fail_with_room_increments_round
  - test_review_fail_at_max_returns_none
  - test_fact_check_low_goes_to_final
  - test_fact_check_medium_returns_none
  - test_fact_check_high_returns_none
  - test_linear_stage_advances_automatically
  - test_stable_artifact_names
  - test_versioned_artifact_names
  - test_invalid_versioned_names
  - test_unknown_type_returns_false
  - test_write_and_read_stable_artifact
  - test_write_and_read_versioned_artifact
  - test_read_missing_artifact_raises
  - test_artifact_exists
  - test_list_artifacts
  - test_list_artifacts_rounds_are_tracked
  - test_delete_artifact
  - test_parse_pass_verdict
  - test_parse_fail_verdict
  - test_parse_missing_verdict
  - test_parse_missing_file
  - test_parse_low_risk
  - test_parse_medium_risk
  - test_parse_high_risk
  - test_parse_missing_risk
  - test_decide_for_idea_received_returns_agent
  - test_decide_for_plan_ready_returns_writer
  - test_decide_for_draft_ready_returns_reviewer
  - test_decide_for_review_ready_with_pass
  - test_decide_for_review_ready_with_fail_and_room
  - test_decide_for_review_ready_with_fail_at_max
  - test_decide_for_fact_check_low_risk
  - test_decide_for_fact_check_high_risk
  - test_decide_for_final_ready_returns_complete
  - test_decide_never_calls_session_manager
  - test_workflow_checkpoint_is_distinct_from_runtime_checkpoint
  - test_review_fail_returns_to_next_round_plan
  - test_fact_check_blockers_prevent_final_ready
  - test_orchestrator_uses_only_explicit_artifacts_and_workflow_state
  - test_workflow_run_persists_runtime_linkage_per_step
  - test_workflow_recovers_after_restart_from_persisted_state
  - test_round_versioned_artifacts_do_not_overwrite_previous_round
  - test_workflow_checkpoint_resume_keeps_same_workflow_run_id
---

# Task Artifact: M3 Article Workflow MVP

## Goal

Implement the Article Workflow MVP on top of the M1/M2 Runtime Core. The workflow must:

- Define `ArticleWorkflowRun`, `WorkflowStatus`, `ArticleStage`, `WorkflowCheckpoint`
- Implement stage state machine with round-based retry
- Implement `ArticleOrchestrator` that decides next agent/checkpoint/transition
- Implement article agents as runtime-facing wrappers
- Implement `ArticleStore` for artifact naming, read/write, listing, validation
- Separate workflow checkpoint from runtime checkpoint

## Related Design Contracts

- M3-D001 through M3-D050 (see `docs/design/m3-article-workflow.md`)
- M3-T001 through M3-T008

## Planned Tests

See `planned_tests` in YAML frontmatter. Each must exist as a skeleton stub before production code is written.

## Design Notes

- `WorkflowStatus` and `ArticleStage` are separate state machines. Status tracks workflow lifecycle; stage tracks article progress.
- Writer shares the main session (user decision), but session isolation is tracked via `session_index` for auditability.
- Checkpoint resolution is explicit via `WorkflowCheckpoint.resolution`, not through `ApprovalService`.
