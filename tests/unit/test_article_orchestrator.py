"""Unit tests for article orchestrator decision logic."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.runtime.approval_service import ApprovalService
from app.runtime.approval_store import ApprovalStore
from app.runtime.event_store import EventStore
from app.runtime.models import AgentSpec, ApprovalStatus, Run, RunStatus, Session
from app.runtime.run_engine import RunEngine
from app.runtime.run_lifecycle import RunLifecycle
from app.runtime.session_manager import SessionManager
from app.runtime.state_store import StateStore
from app.runtime.tool_router import ToolRouter
from app.runtime.workspace_manager import WorkspaceManager
from app.storage.article_store import ArticleStore
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.input import ArticleWorkflowInput
from app.workflows.article.models import (
    ArticleStage,
    RunHistoryEntry,
    ArticleWorkflowRun,
    WorkflowStatus,
)
from app.workflows.article.orchestrator import ArticleOrchestrator, OrchestratorDecision
from app.workflows.article.stages import MAX_ROUNDS_DEFAULT


@pytest.fixture
def tmp_runtime_dir(tmp_path: Path) -> Path:
    return tmp_path / "runtime"


@pytest.fixture
def orchestrator_deps(tmp_runtime_dir: Path):
    state_store = StateStore(tmp_runtime_dir)
    event_store = EventStore(tmp_runtime_dir / "events")
    session_manager = SessionManager(state_store)
    lifecycle = RunLifecycle(state_store, event_store)
    workspace = WorkspaceManager(base_dir=tmp_runtime_dir / "workspace")
    tool_router = ToolRouter(workspace)
    approval_store = ApprovalStore(tmp_runtime_dir)
    approval_service = ApprovalService(
        approval_store=approval_store,
        lifecycle=lifecycle,
        event_store=event_store,
        state_store=state_store,
        on_approved_callback=None,
    )
    engine = RunEngine(
        lifecycle=lifecycle,
        session_manager=session_manager,
        llm_provider=None,
        tool_router=tool_router,
        approval_service=approval_service,
    )
    approval_service._on_approved = lambda run, session, approval: engine.resume_run(
        run, session, AgentSpec(name=run.agent_name, prompt_template="test", allowed_tools=[])
    )
    article_store = ArticleStore(base_dir=tmp_runtime_dir)
    checkpoint_service = CheckpointService(base_dir=tmp_runtime_dir)

    return {
        "engine": engine,
        "session_manager": session_manager,
        "article_store": article_store,
        "checkpoint_service": checkpoint_service,
    }


@pytest.fixture
def orchestrator(orchestrator_deps) -> ArticleOrchestrator:
    return ArticleOrchestrator(
        run_engine=orchestrator_deps["engine"],
        session_manager=orchestrator_deps["session_manager"],
        article_store=orchestrator_deps["article_store"],
        checkpoint_service=orchestrator_deps["checkpoint_service"],
    )


class TestOrchestratorDecisionContract:
    """Pin: orchestrator returns structured decision (M3-D042~M3-D045)."""

    def test_decide_for_idea_received_returns_agent(self, orchestrator: ArticleOrchestrator) -> None:
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.IDEA_RECEIVED)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "intent_clarifier"
        assert decision.next_stage == ArticleStage.INTENT_READY

    def test_decide_for_plan_ready_without_contract_returns_planner(self, orchestrator: ArticleOrchestrator) -> None:
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "planner"

    def test_decide_for_plan_ready_with_contract_no_validation_returns_validator(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "contract_validator"

    def test_decide_for_plan_ready_with_pass_validation_unapproved_returns_checkpoint(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1", "plan_validation",
            '```json\n{"verdict": "PASS"}\n```\n', round=1
        )
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "checkpoint"
        assert decision.checkpoint_reason == "plan_approval_required"

    def test_decide_for_plan_ready_with_pass_validation_approved_returns_writer(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1", "plan_validation",
            '```json\n{"verdict": "PASS"}\n```\n', round=1
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1, plan_approved=True
        )
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "writer"
        assert decision.next_stage == ArticleStage.DRAFT_READY

    def test_planner_run_input_injects_replan_context_before_stage_switch(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", '```json\n{"verdict":"PASS","failed_items":[{"id":"R1"}]}\n```', round=1)
        store.write_artifact("s1", "fact_check", '```json\n{"risk_level":"medium","failed_items":[{"id":"F1"}]}\n```', round=1)
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.FACT_CHECK_READY,
            round=2,
        )
        run_input = orchestrator._build_run_input(
            workflow_run=wf,
            agent_name="planner",
            user_input="",
            article_input=None,
        )
        assert "Replan requirements for this round:" in run_input
        assert "Previous review failed_items count: 1." in run_input
        assert "Previous fact-check failed_items count: 1." in run_input

    def test_planner_replan_with_user_input_still_injects_carryover_context(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", '```json\n{"verdict":"PASS","failed_items":[{"id":"R1"}]}\n```', round=1)
        store.write_artifact("s1", "fact_check", '```json\n{"risk_level":"medium","failed_items":[{"id":"F1"}]}\n```', round=1)
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.FACT_CHECK_READY,
            round=2,
        )
        run_input = orchestrator._build_run_input(
            workflow_run=wf,
            agent_name="planner",
            user_input="请继续",
            article_input=None,
        )
        assert "User input for this step:" in run_input
        assert "请继续" in run_input
        assert "Replan requirements for this round:" in run_input

    def test_plan_validation_fail_items_are_injected_for_same_round_replan(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1",
            "plan",
            "# Plan v1\n\n## Existing Section\nKeep this unless PV1 requires changing it.\n",
            round=1,
        )
        store.write_artifact(
            "s1",
            "plan_validation",
            '```json\n{"verdict":"FAIL","failed_items":[{"id":"PV1","target":"plan","severity":"medium","reason":"Missing acceptance criteria","replan_instruction":"Add concrete acceptance checks"}]}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=1,
            plan_validation_round=1,
        )

        run_input = orchestrator._build_run_input(
            workflow_run=wf,
            agent_name="planner",
            user_input="请继续",
            article_input=None,
        )

        assert "User input for this step:" in run_input
        assert "请继续" in run_input
        assert "Latest plan-validation failed_items to fix:" in run_input
        assert "[PV1] target=plan" in run_input
        assert "Add concrete acceptance checks" in run_input
        assert "Current plan-v1.md to revise:" in run_input
        assert "Existing Section" in run_input
        assert "do not rewrite it from scratch by default" in run_input

    def test_plan_ready_missing_contract_instructs_planner_to_write_contract(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "brief", "# Brief")
        store.write_artifact("s1", "plan", "# Plan v1", round=1)
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=1,
        )

        run_input = orchestrator._build_run_input(
            workflow_run=wf,
            agent_name="planner",
            user_input="",
            article_input=None,
        )

        assert "contract-v1.json is missing" in run_input
        assert "Write contract-v1.json now using fs_write" in run_input
        assert "Do not answer in prose only" in run_input
        assert "Contract is locked" not in run_input

    def test_planner_completed_without_contract_blocks_with_required_path(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "brief", "# Brief")
        store.write_artifact("s1", "plan", "# Plan v1", round=1)
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=1,
        )
        run = Run(
            run_id="r1",
            session_id="sess1",
            agent_name="planner",
            status=RunStatus.COMPLETED,
            output_ref="Plan already exists.",
        )
        session = Session(session_id="sess1", agent_name="planner", workflow_run_id="w1")

        wf = orchestrator.finalize_completed_agent_run(
            wf,
            run,
            session,
            next_stage=ArticleStage.PLAN_READY,
        )

        assert wf.status == WorkflowStatus.BLOCKED
        assert wf.stage == ArticleStage.PLAN_READY
        assert wf.active_checkpoint_id is None
        assert "articles/s1/contract-v1.json" in (wf.last_blocked_reason or "")

    def test_series_context_generated_from_previous_article_and_injected(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "article-one",
            "final",
            "# 第一篇\n\n## 已讲概念\n\n短期记忆、语义记忆。\n\n## 结尾\n\n下一篇讲工程实现。\n",
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="article-two",
            stage=ArticleStage.INTENT_READY,
            round=1,
        )
        input_data = ArticleWorkflowInput(
            slug="article-two",
            raw_idea="讲 Agent 记忆工程化实现",
            series_name="Agent Memory 深度系列",
            series_position="第 2 篇",
            previous_article_slug="article-one",
        )

        orchestrator._ensure_series_context(wf, input_data)
        content = store.read_artifact("article-two", "series_context")
        run_input = orchestrator._build_run_input(
            workflow_run=wf,
            agent_name="planner",
            user_input="",
            article_input=input_data,
        )

        assert "Series name: Agent Memory 深度系列" in content
        assert "Title: 第一篇" in content
        assert "已讲概念" in content
        assert "Series context for this article:" in run_input
        assert "Plan must include a Series Continuity section" in run_input

    def test_contract_validator_with_user_input_still_targets_current_round_plan(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"contract_id":"contract-v1.json"}', round=1)
        store.write_artifact("s1", "plan", "# Plan v2\n\nValidate this current plan.", round=2)
        store.write_artifact(
            "s1",
            "fix_contract",
            '{"round":2,"source_round":1,"source_artifacts":["review-v1.md"],"fix_items":[{"id":"R1"}]}',
            round=2,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=2,
        )

        run_input = orchestrator._build_run_input(
            workflow_run=wf,
            agent_name="contract_validator",
            user_input="原始文章想法不应覆盖验证上下文",
            article_input=None,
        )

        assert "User input for this step:" in run_input
        assert "Contract validation target for this step:" in run_input
        assert "Validate ONLY plan-v2.md" in run_input
        assert "Write ONLY plan-validation-v2.md" in run_input
        assert "Current plan-v2.md to validate:" in run_input
        assert "Validate this current plan." in run_input
        assert "fix_items" in run_input

    def test_first_replan_after_fact_check_uses_target_round_carryover_context(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1",
            "review",
            '```json\n{"verdict":"PASS","failed_items":[{"id":"R1","reason":"Too long","rewrite_instruction":"Compress sections"}]}\n```',
            round=1,
        )
        store.write_artifact(
            "s1",
            "fact_check",
            '```json\n{"risk_level":"medium","required_rewrite":true,"failed_items":[{"id":"F1","reason":"Unsupported number","rewrite_instruction":"Use qualitative wording"}]}\n```',
            round=1,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.FACT_CHECK_READY,
            round=1,
        )

        decision = orchestrator.decide_next_action(wf)
        execution_wf = orchestrator._workflow_run_for_agent_execution(wf, decision)
        run_input = orchestrator._build_run_input(
            workflow_run=execution_wf,
            agent_name="planner",
            user_input="",
            article_input=None,
        )
        spec = orchestrator._build_agent_spec(
            "planner",
            slug="s1",
            raw_idea="",
            round=execution_wf.round,
            workflow_run=execution_wf,
        )

        assert decision.next_agent == "planner"
        assert decision.next_stage == ArticleStage.PLAN_READY
        assert execution_wf.stage == ArticleStage.PLAN_READY
        assert execution_wf.round == 2
        assert "Previous review failed_items count: 1." in run_input
        assert "[R1]" in run_input
        assert "Previous fact-check failed_items count: 1." in run_input
        assert "[F1]" in run_input
        assert "plan-v2.md" in spec.prompt_template
        assert "contract-v2.json" in spec.prompt_template

    def test_writer_prompt_requires_source_labels_for_precise_claims(
        self, orchestrator: ArticleOrchestrator
    ) -> None:
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=2,
        )

        spec = orchestrator._build_agent_spec(
            "writer",
            slug="s1",
            raw_idea="",
            round=2,
            workflow_run=wf,
        )

        assert "Source annotation rules for Writer" in spec.prompt_template
        assert "precise number, percentage, threshold" in spec.prompt_template
        assert "[Source: research.md#S2]" in spec.prompt_template
        assert "softening words" in spec.prompt_template

    def test_researcher_prompt_prioritizes_evidence_sources(
        self, orchestrator: ArticleOrchestrator
    ) -> None:
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.INTENT_READY,
            round=1,
        )

        spec = orchestrator._build_agent_spec(
            "researcher",
            slug="s1",
            raw_idea="",
            round=1,
            workflow_run=wf,
        )

        assert "Source priority rules for Researcher" in spec.prompt_template
        assert "peer-reviewed papers" in spec.prompt_template
        assert "Anthropic, OpenAI" in spec.prompt_template
        assert "Do not treat GitHub stars alone as factual proof" in spec.prompt_template
        assert "Evidence Map" in spec.prompt_template
        assert "mark it as unsupported" in spec.prompt_template

    def test_reviewer_prompt_fails_unsourced_precise_claims_before_fact_check(
        self, orchestrator: ArticleOrchestrator
    ) -> None:
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.DRAFT_READY,
            round=2,
        )

        spec = orchestrator._build_agent_spec(
            "reviewer",
            slug="s1",
            raw_idea="",
            round=2,
            workflow_run=wf,
        )

        assert "Reviewer must fail any precise number" in spec.prompt_template
        assert "lacks an inline source label" in spec.prompt_template
        assert "removed by default and rewritten qualitatively" in spec.prompt_template
        assert "Only keep the precise value if the writer can add" in spec.prompt_template

    def test_fact_checker_prompt_requires_delete_or_source_for_unsourced_numbers(
        self, orchestrator: ArticleOrchestrator
    ) -> None:
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.REVIEW_READY,
            round=2,
        )

        spec = orchestrator._build_agent_spec(
            "fact_checker",
            slug="s1",
            raw_idea="",
            round=2,
            workflow_run=wf,
        )

        assert "precise number, percentage, threshold" in spec.prompt_template
        assert "failed_items even when the overall risk_level is low" in spec.prompt_template
        assert "adding only softening words is not sufficient" in spec.prompt_template

    def test_plan_ready_ignores_noncanonical_plan_validation_version(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 2}', round=2)
        store.write_artifact("s1", "plan_validation", '```json\n{"verdict":"PASS"}\n```', round=0)
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=2,
            plan_validation_round=1,
        )

        decision = orchestrator.decide_next_action(wf)

        assert decision.action == "agent"
        assert decision.next_agent == "contract_validator"

    def test_plan_ready_uses_current_article_round_plan_validation_only(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 2}', round=2)
        store.write_artifact("s1", "plan_validation", '```json\n{"verdict":"PASS"}\n```', round=1)
        store.write_artifact(
            "s1",
            "plan_validation",
            '```json\n{"verdict":"FAIL","failed_items":[{"id":"PV2","target":"plan","severity":"medium"}]}\n```',
            round=2,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=2,
            plan_validation_round=1,
        )

        decision = orchestrator.decide_next_action(wf)

        assert decision.action == "agent"
        assert decision.next_agent == "planner"
        assert "Plan validation failed" in (decision.reason or "")

    def test_round2_missing_carryover_mapping_replans_same_round(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AFPY_REPLAN_CARRYOVER_MAX_ATTEMPTS", "3")
        store = orchestrator_deps["article_store"]
        # Round 1 artifacts with failed items to trigger carryover requirement.
        store.write_artifact("s1", "review", '```json\n{"verdict":"PASS","failed_items":[{"id":"R1"}]}\n```', round=1)
        store.write_artifact("s1", "fact_check", '```json\n{"risk_level":"medium","failed_items":[{"id":"F1"}]}\n```', round=1)
        # Round 2 plan/contract/validation exist, but plan lacks keep/fix mapping.
        store.write_artifact("s1", "contract", '{"round": 2}', round=2)
        store.write_artifact("s1", "plan", "# Execution Plan v2\n\nNo carryover mapping.\n", round=2)
        store.write_artifact("s1", "plan_validation", '```json\n{"verdict":"PASS"}\n```', round=2)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=2)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "planner"
        assert decision.next_stage == ArticleStage.PLAN_READY

    def test_round2_carryover_mapping_missing_failed_ids_replans(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AFPY_REPLAN_CARRYOVER_MAX_ATTEMPTS", "3")
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", '```json\n{"verdict":"PASS","failed_items":[{"id":"R1"},{"id":"R2"}]}\n```', round=1)
        store.write_artifact("s1", "contract", '{"round": 2}', round=2)
        store.write_artifact(
            "s1",
            "plan",
            "# Execution Plan v2\n\n## Carryover Plan\n- Keep as-is items: ...\n- Fix-now items: R1 only.\n",
            round=2,
        )
        store.write_artifact("s1", "plan_validation", '```json\n{"verdict":"PASS"}\n```', round=2)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=2)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "planner"

    def test_round2_carryover_mapping_with_all_failed_ids_passes_to_checkpoint_or_writer(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", '```json\n{"verdict":"PASS","failed_items":[{"id":"R1"}]}\n```', round=1)
        store.write_artifact("s1", "fact_check", '```json\n{"risk_level":"medium","failed_items":[{"id":"F1"}]}\n```', round=1)
        store.write_artifact("s1", "contract", '{"round": 2}', round=2)
        store.write_artifact(
            "s1",
            "plan",
            "# Execution Plan v2\n\n## Carryover Plan\n- Keep items: ...\n- Fix-now items: map R1 and F1 to concrete changes.\n",
            round=2,
        )
        store.write_artifact(
            "s1",
            "fix_contract",
            '{"round":2,"source_round":1,"source_artifacts":["review-v1.md","fact-check-v1.md"],"fix_items":[{"id":"R1"},{"id":"F1"}]}',
            round=2,
        )
        store.write_artifact("s1", "plan_validation", '```json\n{"verdict":"PASS"}\n```', round=2)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=2)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action in {"checkpoint", "agent"}
        # If unapproved -> checkpoint; if approved -> writer
        if decision.action == "agent":
            assert decision.next_agent == "writer"

    def test_round2_fix_contract_is_generated_from_previous_diagnostics(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", '```json\n{"verdict":"PASS","failed_items":[{"id":"R1","reason":"too long","rewrite_instruction":"shorten"}]}\n```', round=1)
        store.write_artifact("s1", "fact_check", '```json\n{"risk_level":"medium","failed_items":[{"id":"F1","reason":"unsupported number","rewrite_instruction":"soften"}]}\n```', round=1)
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1",
            "plan",
            "# Execution Plan v2\n\n## Carryover Plan\n- Keep items: ...\n- Fix-now items: R1 and F1.\n",
            round=2,
        )

        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=2)
        decision = orchestrator.decide_next_action(wf)

        assert decision.next_agent == "contract_validator"
        fix_contract = store.read_fix_contract("s1", 2)
        assert fix_contract is not None
        assert fix_contract["source_round"] == 1
        assert fix_contract["source_artifacts"] == ["review-v1.md", "fact-check-v1.md"]
        assert {item["id"] for item in fix_contract["fix_items"]} == {"R1", "F1"}

    def test_round3_replan_reuses_latest_prior_contract_without_requesting_contract_v3(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1",
            "review",
            '```json\n{"verdict":"PASS","failed_items":[{"id":"R1","reason":"issue","rewrite_instruction":"fix"}]}\n```',
            round=2,
        )
        store.write_artifact(
            "s1",
            "fact_check",
            '```json\n{"risk_level":"medium","required_rewrite":true,"failed_items":[{"id":"F1","reason":"risk","rewrite_instruction":"soften"}]}\n```',
            round=2,
        )
        store.write_artifact(
            "s1",
            "fix_contract",
            '{"round":3,"source_round":2,"source_artifacts":["review-v2.md","fact-check-v2.md"],"fix_items":[{"id":"R1"},{"id":"F1"}]}',
            round=3,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=3,
        )

        decision = orchestrator.decide_next_action(wf)
        run_input = orchestrator._build_run_input(
            workflow_run=wf,
            agent_name="planner",
            user_input="",
            article_input=None,
        )

        assert decision.action == "agent"
        assert decision.next_agent == "planner"
        assert "no plan-v3.md; run planner first" in (decision.reason or "")
        assert "contract-v3.json is missing" not in run_input
        assert "Write contract-v3.json" not in run_input
        assert "Contract is locked for this replan step. Do not write contract-v3.json." in run_input
        assert "Only update plan-v3.md." in run_input

    def test_round3_replan_with_plan_runs_contract_validator(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1",
            "review",
            '```json\n{"verdict":"PASS","failed_items":[{"id":"R1","reason":"issue","rewrite_instruction":"fix"}]}\n```',
            round=2,
        )
        store.write_artifact(
            "s1",
            "fact_check",
            '```json\n{"risk_level":"medium","required_rewrite":true,"failed_items":[{"id":"F1","reason":"risk","rewrite_instruction":"soften"}]}\n```',
            round=2,
        )
        store.write_artifact(
            "s1",
            "fix_contract",
            '{"round":3,"source_round":2,"source_artifacts":["review-v2.md","fact-check-v2.md"],"fix_items":[{"id":"R1"},{"id":"F1"}]}',
            round=3,
        )
        store.write_artifact(
            "s1",
            "plan",
            "# Execution Plan v3\n\n## Carryover Plan\n- Fix-now items: R1 and F1.\n",
            round=3,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=3,
        )

        decision = orchestrator.decide_next_action(wf)

        assert decision.action == "agent"
        assert decision.next_agent == "contract_validator"

    def test_round2_fix_contract_must_use_immediately_previous_round_sources(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AFPY_REPLAN_CARRYOVER_MAX_ATTEMPTS", "3")
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", '```json\n{"verdict":"PASS","failed_items":[{"id":"R2"}]}\n```', round=2)
        store.write_artifact("s1", "contract", '{"round": 3}', round=3)
        store.write_artifact(
            "s1",
            "plan",
            "# Execution Plan v3\n\n## Carryover Plan\n- Keep items: ...\n- Fix-now items: R2.\n",
            round=3,
        )
        store.write_artifact(
            "s1",
            "fix_contract",
            '{"round":3,"source_round":1,"source_artifacts":["review-v1.md"],"fix_items":[{"id":"R2"}]}',
            round=3,
        )
        store.write_artifact("s1", "plan_validation", '```json\n{"verdict":"PASS"}\n```', round=3)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=3)

        decision = orchestrator.decide_next_action(wf)

        assert decision.action == "checkpoint"
        assert decision.checkpoint_reason == "plan_approval_required"
        fix_contract = store.read_fix_contract("s1", 3)
        assert fix_contract is not None
        assert fix_contract["source_round"] == 2
        assert fix_contract["source_artifacts"] == ["review-v2.md"]
        assert {item["id"] for item in fix_contract["fix_items"]} == {"R2"}

    def test_contract_validator_without_plan_validation_file_auto_resolves_for_retry(
        self, orchestrator: ArticleOrchestrator
    ) -> None:
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=2)
        run = Run(
            run_id="r1",
            session_id="sess1",
            agent_name="contract_validator",
            status=RunStatus.COMPLETED,
            output_ref="PASS but no file",
        )
        session = Session(session_id="sess1", agent_name="contract_validator", workflow_run_id="w1")

        wf = orchestrator.finalize_completed_agent_run(wf, run, session, next_stage=ArticleStage.PLAN_READY)

        assert wf.status == WorkflowStatus.RUNNING
        assert wf.stage == ArticleStage.PLAN_READY
        assert wf.active_checkpoint_id is None

    def test_round2_missing_carryover_mapping_hits_checkpoint_after_retry_limit(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AFPY_REPLAN_CARRYOVER_MAX_ATTEMPTS", "1")
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", '```json\n{"verdict":"PASS","failed_items":[{"id":"R1"}]}\n```', round=1)
        store.write_artifact("s1", "contract", '{"round": 2}', round=2)
        store.write_artifact("s1", "plan", "# Execution Plan v2\n\nNo carryover mapping.\n", round=2)
        store.write_artifact("s1", "plan_validation", '```json\n{"verdict":"PASS"}\n```', round=2)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=2)
        wf.run_history.append(
            RunHistoryEntry(
                stage=ArticleStage.PLAN_READY,
                round=2,
                agent="planner",
                run_id="r1",
                session_id="s1",
                produced_artifacts=[],
            )
        )
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "checkpoint"
        assert decision.checkpoint_reason == "plan_carryover_mapping_missing"

    def test_decide_for_draft_ready_returns_reviewer(self, orchestrator: ArticleOrchestrator) -> None:
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.DRAFT_READY)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "reviewer"
        assert decision.next_stage == ArticleStage.REVIEW_READY

    def test_decide_for_review_ready_with_pass(self, orchestrator: ArticleOrchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", "VERDICT: PASS\n", round=1)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.REVIEW_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "fact_checker"
        assert decision.next_stage == ArticleStage.FACT_CHECK_READY

    def test_decide_for_research_ready_with_sufficient_sources(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AFPY_RESEARCH_MIN_SOURCES", "2")
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1",
            "research",
            "# Research Memo\n\n**搜索来源数量：** 2 篇\n\n- [A](https://a.com)\n- [B](https://b.com)\n",
        )
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.RESEARCH_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "planner"
        assert decision.next_stage == ArticleStage.BRIEF_READY

    def test_decide_for_research_ready_with_insufficient_sources_goes_checkpoint(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AFPY_RESEARCH_MIN_SOURCES", "2")
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1",
            "research",
            "# Research Memo\n\n**搜索来源数量：** 0 篇\n\n## 是否足够进入 Planner\n\ninsufficient\n",
        )
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.RESEARCH_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "checkpoint"
        assert decision.checkpoint_reason == "research_sources_insufficient"

    def test_decide_for_review_ready_with_fail_and_room(self, orchestrator: ArticleOrchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", "VERDICT: FAIL\n", round=1)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.REVIEW_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "checkpoint"
        assert decision.checkpoint_reason == "review_failed"
        assert decision.next_stage == ArticleStage.PLAN_READY

    def test_decide_for_review_ready_with_fail_at_max(self, orchestrator: ArticleOrchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", "VERDICT: FAIL\n", round=MAX_ROUNDS_DEFAULT)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.REVIEW_READY, round=MAX_ROUNDS_DEFAULT)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "block"

    def test_decide_for_review_ready_with_pass_and_suggested_rewrite(
        self,
        orchestrator: ArticleOrchestrator,
        orchestrator_deps,
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1",
            "review",
            "VERDICT: PASS\nsuggested_rewrite: true\n",
            round=1,
        )
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.REVIEW_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "fact_checker"
        assert decision.next_stage == ArticleStage.FACT_CHECK_READY

    def test_decide_for_fact_check_low_risk(self, orchestrator: ArticleOrchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "fact_check", "总体风险：low\n", round=1)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.FACT_CHECK_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_stage == ArticleStage.FINAL_READY

    def test_decide_for_low_risk_fact_check_with_failed_items_routes_to_planner(
        self,
        orchestrator: ArticleOrchestrator,
        orchestrator_deps,
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1",
            "fact_check",
            (
                '```json\n{"risk_level":"low","required_rewrite":false,'
                '"failed_items":[{"id":"FC1","claim":"80% unsupported",'
                '"rewrite_instruction":"Delete the exact number or add a source."}]}\n```'
            ),
            round=1,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.FACT_CHECK_READY,
            round=1,
        )

        decision = orchestrator.decide_next_action(wf)

        assert decision.action == "agent"
        assert decision.next_agent == "planner"
        assert decision.next_stage == ArticleStage.PLAN_READY
        assert decision.reason == "Fact-check reports low risk with failed items."

    def test_decide_for_low_risk_fact_check_with_failed_items_at_max_round_blocks(
        self,
        orchestrator: ArticleOrchestrator,
        orchestrator_deps,
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1",
            "fact_check",
            (
                '```json\n{"risk_level":"low","required_rewrite":false,'
                '"failed_items":[{"id":"FC1","claim":"80% unsupported",'
                '"rewrite_instruction":"Delete the exact number or add a source."}]}\n```'
            ),
            round=MAX_ROUNDS_DEFAULT,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.FACT_CHECK_READY,
            round=MAX_ROUNDS_DEFAULT,
        )

        decision = orchestrator.decide_next_action(wf)

        assert decision.action == "block"
        assert decision.reason == (
            f"Fact-check reports low risk and max rounds ({MAX_ROUNDS_DEFAULT}) reached."
        )

    def test_decide_for_fact_check_high_risk(self, orchestrator: ArticleOrchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "fact_check", "总体风险：high\n", round=1)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.FACT_CHECK_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "planner"
        assert decision.next_stage == ArticleStage.PLAN_READY

    def test_decide_for_fact_check_high_risk_at_max_round_blocks(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "fact_check", "总体风险：high\n", round=MAX_ROUNDS_DEFAULT)
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.FACT_CHECK_READY,
            round=MAX_ROUNDS_DEFAULT,
        )
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "block"

    def test_decide_for_fact_check_missing_artifact(self, orchestrator: ArticleOrchestrator) -> None:
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.FACT_CHECK_READY,
            round=1,
        )
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "block"
        assert "fact-check-v1.md" in (decision.reason or "")

    def test_fact_checker_completed_without_fact_check_file_persists_structured_output(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.REVIEW_READY,
            round=2,
        )
        run = Run(
            run_id="r1",
            session_id="sess1",
            agent_name="fact_checker",
            status=RunStatus.COMPLETED,
            output_ref="# Fact Check\n\n总体风险：low\n",
        )
        session = Session(session_id="sess1", agent_name="fact_checker", workflow_run_id="w1")

        wf = orchestrator.finalize_completed_agent_run(
            wf,
            run,
            session,
            next_stage=ArticleStage.FACT_CHECK_READY,
        )

        assert store.artifact_exists("s1", "fact_check", round=2)
        assert store.read_structured_fact_check_result("s1", 2)["risk_level"] == "low"
        assert wf.status == WorkflowStatus.RUNNING
        assert wf.stage == ArticleStage.FACT_CHECK_READY
        assert wf.active_checkpoint_id is None

    def test_writer_completed_without_draft_file_blocks_without_fake_checkpoint(
        self, orchestrator: ArticleOrchestrator
    ) -> None:
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=1,
        )
        run = Run(
            run_id="r-writer",
            session_id="sess-writer",
            agent_name="writer",
            status=RunStatus.COMPLETED,
            output_ref="I wrote the draft.",
        )
        session = Session(session_id="sess-writer", agent_name="writer", workflow_run_id="w1")

        wf = orchestrator.finalize_completed_agent_run(
            wf,
            run,
            session,
            next_stage=ArticleStage.DRAFT_READY,
        )

        assert wf.status == WorkflowStatus.BLOCKED
        assert wf.stage == ArticleStage.PLAN_READY
        assert wf.active_checkpoint_id is None
        assert "articles/s1/draft-v1.md" in (wf.last_blocked_reason or "")

    def test_reviewer_completed_without_review_file_persists_structured_output(
        self, orchestrator: ArticleOrchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.DRAFT_READY,
            round=2,
        )
        run = Run(
            run_id="r-review",
            session_id="sess-review",
            agent_name="reviewer",
            status=RunStatus.COMPLETED,
            output_ref=(
                "# Review v2\n\n"
                "```json\n"
                '{"review_version":"review_result_v1","verdict":"PASS",'
                '"score":88,"suggested_rewrite":false,"failed_items":[]}'
                "\n```\n"
            ),
        )
        session = Session(
            session_id="sess-review",
            agent_name="reviewer",
            workflow_run_id="w1",
        )

        wf = orchestrator.finalize_completed_agent_run(
            wf,
            run,
            session,
            next_stage=ArticleStage.REVIEW_READY,
        )

        assert store.artifact_exists("s1", "review", round=2)
        assert store.read_structured_review_result("s1", 2)["verdict"] == "PASS"
        assert wf.stage == ArticleStage.REVIEW_READY
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "fact_checker"

    def test_decide_for_final_ready_returns_complete(
        self,
        orchestrator: ArticleOrchestrator,
        orchestrator_deps,
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "final", "# Final\n")
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.FINAL_READY)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "complete"

    def test_decide_for_final_ready_missing_artifact_fails(self, orchestrator: ArticleOrchestrator) -> None:
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.FINAL_READY)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "fail"
        assert "Final artifact missing:" in (decision.reason or "")


class TestOrchestratorUsesOnlyExplicitArtifacts:
    """Pin: orchestrator does not read session message history (M3-T004 / M3-D043)."""

    def test_decide_never_calls_session_manager(self, orchestrator: ArticleOrchestrator, orchestrator_deps, monkeypatch) -> None:
        from unittest.mock import MagicMock
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY)
        mock_get_messages = MagicMock()
        monkeypatch.setattr(orchestrator_deps["session_manager"], "get_messages", mock_get_messages)
        orchestrator.decide_next_action(wf)
        mock_get_messages.assert_not_called()
