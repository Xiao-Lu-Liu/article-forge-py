# M3 Article Workflow MVP — Implementation Map

## Design -> Code References

### Models
- [x] M3-D001 -> `app/workflows/article/models.py::ArticleWorkflowRun`
- [x] M3-D006 -> `app/workflows/article/models.py::WorkflowStatus`
- [x] M3-D007 -> `app/workflows/article/models.py::WorkflowCheckpoint`
- [x] M3-D008 -> `app/workflows/article/models.py::ArticleWorkflowRun`
- [x] M3-D009 -> `app/workflows/article/models.py::ArticleWorkflowRun.session_index`
- [x] M3-D010 -> `app/workflows/article/models.py::ArticleWorkflowRun.run_history`
- [x] M3-D011 -> `app/workflows/article/models.py::ArticleWorkflowRun.latest_run_id`
- [x] M3-D024 -> `app/workflows/article/models.py::ArticleStage`
- [x] M3-D034 -> `app/workflows/article/models.py::ArticleWorkflowRun.round`
- [x] M3-D049 -> `app/workflows/article/models.py::ArticleWorkflowRun.from_dict`
- [x] M3-D050 -> `app/workflows/article/models.py::RunHistoryEntry`

### Stages
- [x] M3-D002 -> `app/workflows/article/stages.py::can_transition`
- [x] M3-D025 -> `app/workflows/article/stages.py::can_transition`
- [x] M3-D026 -> `app/workflows/article/stages.py::can_transition`
- [x] M3-D027 -> `app/workflows/article/stages.py::can_transition`
- [x] M3-D028 -> `app/workflows/article/stages.py::can_transition`
- [x] M3-D029 -> `app/workflows/article/stages.py::can_transition`
- [x] M3-D030 -> `app/workflows/article/stages.py::can_transition`
- [x] M3-D031 -> `app/workflows/article/stages.py::can_transition`
- [x] M3-D032 -> `app/workflows/article/stages.py::can_transition`
- [x] M3-D033 -> `app/workflows/article/stages.py::can_transition`
- [x] M3-D035 -> `app/workflows/article/stages.py::should_increment_round`
- [x] M3-D036 -> `app/workflows/article/stages.py::determine_next_stage`

### Orchestrator
- [x] M3-D003 -> `app/workflows/article/orchestrator.py::ArticleOrchestrator`
- [x] M3-D042 -> `app/workflows/article/orchestrator.py::ArticleOrchestrator.decide_next_action`
- [x] M3-D043 -> `app/workflows/article/orchestrator.py::ArticleOrchestrator.decide_next_action`
- [x] M3-D044 -> `app/workflows/article/orchestrator.py::ArticleOrchestrator.decide_next_action`
- [x] M3-D045 -> `app/workflows/article/orchestrator_decisions.py::OrchestratorDecision`
- [x] M3-D046 -> `app/workflows/article/orchestrator_runtime.py::AgentRuntime.mark_blocked_or_failed`
- [x] M3-D047 -> `app/workflows/article/orchestrator.py::ArticleOrchestrator.step`
- [x] M3-D048 -> `app/workflows/article/orchestrator_decisions.py::DecisionEngine._decide_after_fact_check`
- [x] M3-D041 -> `app/workflows/article/orchestrator.py::ArticleOrchestrator.step`

### Agents
- [x] M3-D004 -> `app/workflows/article/agents/intent_clarifier.py::build_agent_spec`
- [x] M3-D004 -> `app/workflows/article/agents/researcher.py::build_agent_spec`
- [x] M3-D004 -> `app/workflows/article/agents/planner.py::build_agent_spec`
- [x] M3-D004 -> `app/workflows/article/agents/writer.py::build_agent_spec`
- [x] M3-D004 -> `app/workflows/article/agents/reviewer.py::build_agent_spec`
- [x] M3-D004 -> `app/workflows/article/agents/fact_checker.py::build_agent_spec`

### Article Store
- [x] M3-D005 -> `app/storage/article_store.py::ArticleStore`
- [x] M3-D012 -> `app/storage/article_store.py::ArticleStore.artifact_path`
- [x] M3-D013 -> `app/storage/article_store.py::ArticleStore.artifact_path`
- [x] M3-D014 -> `app/storage/article_store.py::ArticleStore.artifact_path`
- [x] M3-D015 -> `app/storage/article_store.py::ArticleStore.artifact_path`
- [x] M3-D016 -> `app/storage/article_store.py::ArticleStore.artifact_path`
- [x] M3-D017 -> `app/storage/article_store.py::ArticleStore.artifact_path`
- [x] M3-D018 -> `app/storage/article_store.py::ArticleStore.artifact_path`
- [x] M3-D019 -> `app/storage/article_store.py::ArticleStore.artifact_path`
- [x] M3-D020 -> `app/storage/article_store.py::ArticleStore.validate_artifact_name`
- [x] M3-D021 -> `app/storage/article_store.py::ArticleStore.validate_artifact_name`
- [x] M3-D022 -> `app/storage/article_store.py::ArticleStore.read_fact_check_risk`
- [x] M3-D023 -> `app/storage/article_store.py::ArticleStore`

### Checkpoint
- [x] M3-D037 -> `app/workflows/article/checkpoint.py::CheckpointService`
- [x] M3-D038 -> `app/workflows/article/checkpoint.py::CheckpointService`
- [x] M3-D039 -> `app/workflows/article/models.py::WorkflowCheckpoint`
- [x] M3-D040 -> `app/workflows/article/checkpoint.py::CheckpointService.resolve_checkpoint`

## Test -> Code References

- [x] M3-T001 -> `test_workflow_checkpoint_is_distinct_from_runtime_checkpoint`
- [x] M3-T002 -> `test_review_fail_returns_to_next_round_plan`
- [x] M3-T003 -> `test_fact_check_blockers_prevent_final_ready`
- [x] M3-T004 -> `test_orchestrator_uses_only_explicit_artifacts_and_workflow_state`
- [x] M3-T005 -> `test_workflow_run_persists_runtime_linkage_per_step`
- [x] M3-T006 -> `test_workflow_recovers_after_restart_from_persisted_state`
- [x] M3-T007 -> `test_round_versioned_artifacts_do_not_overwrite_previous_round`
- [x] M3-T008 -> `test_workflow_checkpoint_resume_keeps_same_workflow_run_id`
