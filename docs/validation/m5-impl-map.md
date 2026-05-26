# M5 Intent Clarification Loop Control — Implementation Map

## Design -> Code References

- [x] M5C-D001 -> `app/workflows/article/intent_clarification.py::extract_intent_clarification_prompt`
- [x] M5C-D002 -> `app/ui/pages/workflow_detail.py::_render_intent_gate_status`
- [x] M5C-D003 -> `app/workflows/article/orchestrator.py::ArticleOrchestrator.step`
- [x] M5C-D004 -> `app/runtime/bootstrap.py::RuntimeBootstrap._on_approved_callback`
- [x] M5C-D005 -> `app/workflows/article/intent_clarification.py::extract_intent_protocol_metadata`
- [x] M5C-D006 -> `app/workflows/article/intent_clarification.py::_questions_empty`
- [x] M5C-D007 -> `app/workflows/article/intent_clarification.py::extract_intent_clarification_prompt`
- [x] M5C-D008 -> `app/workflows/article/intent_clarification.py::_extract_question_section`
- [x] M5C-D009 -> `app/workflows/article/orchestrator.py::ArticleOrchestrator.step`
- [x] M5C-D010 -> `app/workflows/article/models.py::ArticleWorkflowRun`
- [x] M5C-D011 -> `app/workflows/article/orchestrator.py::ArticleOrchestrator.step`
- [x] M5C-D012 -> `app/ui/pages/workflow_detail.py::_render_intent_gate_status`
- [x] M5C-D013 -> `app/service/workflow_service.py::WorkflowService.submit_detected_intent_answer`
- [x] M5C-D014 -> `app/ui/pages/workflow_detail.py::_render_intent_gate_status`
- [x] M5C-D015 -> `app/ui/pages/workflow_detail.py::render`
- [x] M5C-D016 -> `app/workflows/article/models.py::ArticleWorkflowRun`
- [x] M5C-D017 -> `app/workflows/article/models.py::ArticleWorkflowRun`
- [x] M5C-D018 -> `app/workflows/article/intent_clarification.py::extract_intent_clarification_prompt`
- [x] M5C-D019 -> `app/workflows/article/orchestrator_runtime.py::AgentRuntime.update_artifact_index`
- [x] M5C-D020 -> `app/workflows/article/orchestrator_runtime.py::AgentRuntime.emit_event`
- [x] M5C-D021 -> `app/workflows/article/intent_clarification.py::extract_intent_clarification_prompt`
- [x] M5C-D022 -> `app/ui/pages/workflow_detail.py::_render_intent_gate_status`
- [x] M5C-D023 -> `app/workflows/article/orchestrator.py::ArticleOrchestrator.step`
- [x] M5C-D024 -> `app/runtime/approval_service.py::ApprovalService.resolve`

## Test -> Code References

- [x] M5C-T001 -> `test_intent_v2_ready_with_empty_questions_returns_none`
- [x] M5C-T002 -> `test_intent_v2_needs_clarification_returns_questions`
- [x] M5C-T003 -> `test_extract_intent_options_from_intent_v2_json`
- [x] M5C-T004 -> `test_begin_workflow_step_auto_resolves_intent_max_round_checkpoint`
- [x] M5C-T005 -> `test_intent_clarification_exceed_max_rounds_with_recommendation_autoproceeds`
- [x] M5C-T006 -> `test_approval_resolution_resumes_same_run`
- [x] M5C-T007 -> `test_extract_intent_structured_summary_from_payload_content`
- [x] M5C-T008 -> `test_intent_clarification_loops_until_ready_with_realistic_article_input`
- [x] M5C-T009 -> `test_intent_clarification_exceed_max_rounds_with_feedback_autoproceeds`
- [x] M5C-T010 -> `test_minimal_e2e_workflow_intent_choice_answer_resume_to_research`
- [x] M5C-T011 -> `test_research_web_search_records_backend_and_sources`
