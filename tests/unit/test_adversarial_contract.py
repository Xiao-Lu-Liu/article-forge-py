"""Unit tests for adversarial contract workflow (M6).

Pins behavior from docs/design/adversarial-contract-workflow-technical-plan.md.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.runtime.approval_service import ApprovalService
from app.runtime.approval_store import ApprovalStore
from app.runtime.event_store import EventStore
from app.runtime.models import AgentSpec
from app.runtime.run_engine import RunEngine
from app.runtime.run_lifecycle import RunLifecycle
from app.runtime.session_manager import SessionManager
from app.runtime.state_store import StateStore
from app.runtime.tool_router import ToolRouter
from app.runtime.workspace_manager import WorkspaceManager
from app.storage.article_store import ArticleStore
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.models import (
    ArticleStage,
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
        "event_store": event_store,
    }


@pytest.fixture
def orchestrator(orchestrator_deps) -> ArticleOrchestrator:
    return ArticleOrchestrator(
        run_engine=orchestrator_deps["engine"],
        session_manager=orchestrator_deps["session_manager"],
        article_store=orchestrator_deps["article_store"],
        checkpoint_service=orchestrator_deps["checkpoint_service"],
        event_store=orchestrator_deps["event_store"],
    )


class TestPhase1StructuredContractMVP:
    """Phase 1: contract artifact, plan validation, approval checkpoint."""

    def test_planner_writes_contract_before_writer(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        # No contract yet -> planner
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.next_agent == "planner"

    def test_contract_validator_fail_replans_without_human_checkpoint(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1", "plan_validation",
            '```json\n{"verdict": "FAIL", "failed_items": [{"id": "PV1", "target": "plan", "severity": "high"}]}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1,
            plan_validation_round=1,
        )
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "planner"

    def test_contract_validator_contract_target_requires_checkpoint(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1",
            "plan_validation",
            '```json\n{"verdict": "FAIL", "failed_items": [{"id": "PV1", "target": "contract", "severity": "high"}]}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1,
            plan_validation_round=1,
        )
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "checkpoint"
        assert decision.checkpoint_reason == "contract_revision_required"

    def test_plan_validation_plan_fail_at_retry_limit_is_recoverable_checkpoint(
        self, orchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 2}', round=2)
        store.write_artifact(
            "s1",
            "plan_validation",
            '```json\n{"verdict": "FAIL", "failed_items": [{"id": "PV1", "target": "plan_contract_alignment", "severity": "medium"}]}\n```\n',
            round=2,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=2,
            plan_validation_round=2,
            max_plan_validation_rounds=2,
        )

        decision = orchestrator.decide_next_action(wf)

        assert decision.action == "checkpoint"
        assert decision.checkpoint_reason == "plan_validation_retry_required"
        assert "can be repaired without changing the contract" in (decision.checkpoint_prompt or "")

    def test_plan_validation_retry_checkpoint_auto_routes_back_to_planner(
        self, orchestrator, orchestrator_deps
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 2}', round=2)
        store.write_artifact(
            "s1",
            "plan_validation",
            '```json\n{"verdict": "FAIL", "failed_items": [{"id": "PV1", "target": "plan_contract_alignment", "severity": "medium"}]}\n```\n',
            round=2,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.PLAN_READY,
            round=2,
            plan_validation_round=2,
            max_plan_validation_rounds=2,
        )
        wf = orchestrator._create_checkpoint_step(
            wf,
            OrchestratorDecision(
                action="checkpoint",
                checkpoint_reason="plan_validation_retry_required",
                checkpoint_prompt="retry plan repair",
            ),
        )

        assert wf.status == WorkflowStatus.RUNNING
        assert wf.active_checkpoint_id is None
        assert wf.stage == ArticleStage.PLAN_READY
        assert wf.plan_approved is False
        assert wf.max_plan_validation_rounds == 3

        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "planner"

    def test_contract_revision_checkpoint_allows_contract_revision(self, orchestrator, orchestrator_deps) -> None:
        wf = ArticleWorkflowRun(
            workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1,
        )
        wf = orchestrator._create_checkpoint_step(
            wf,
            OrchestratorDecision(
                action="checkpoint",
                checkpoint_reason="contract_revision_required",
                checkpoint_prompt="approve contract revision",
            ),
        )
        assert wf.active_checkpoint_id is not None
        orchestrator_deps["checkpoint_service"].resolve_checkpoint(
            wf.active_checkpoint_id,
            "continue",
        )

        wf = orchestrator._handle_checkpoint_resolution(wf)
        assert wf.contract_revision_allowed is True
        assert wf.stage == ArticleStage.PLAN_READY
        assert wf.plan_approved is False

    def test_contract_validator_pass_requires_human_plan_approval(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1", "plan_validation",
            '```json\n{"verdict": "PASS"}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1,
        )
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "checkpoint"
        assert decision.checkpoint_reason == "plan_approval_required"

    def test_contract_validator_pass_emits_plan_validation_passed_event(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        event_store = orchestrator_deps["event_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1", "plan_validation",
            '```json\n{"verdict": "PASS"}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1,
        )
        orchestrator.decide_next_action(wf)
        events = event_store.read_all("global")
        passed_events = [e for e in events if e.event_type == "workflow.plan_validation.passed"]
        assert len(passed_events) == 1
        assert passed_events[0].payload["workflow_run_id"] == "w1"
        assert passed_events[0].payload["round"] == 1

    def test_step_emits_workflow_decision_event(self, orchestrator, orchestrator_deps) -> None:
        event_store = orchestrator_deps["event_store"]
        wf = ArticleWorkflowRun(
            workflow_run_id="w1",
            slug="s1",
            stage=ArticleStage.IDEA_RECEIVED,
            round=1,
        )
        orchestrator.step(wf, user_input="test")
        events = event_store.read_all("global")
        decision_events = [e for e in events if e.event_type == "workflow.decision.made"]
        assert decision_events
        latest = decision_events[-1]
        assert latest.payload["workflow_run_id"] == "w1"
        assert latest.payload["from_stage"] == "idea_received"
        assert latest.payload["action"] == "agent"
        assert latest.payload["next_agent"] == "intent_clarifier"
        assert latest.payload["next_stage"] == "intent_ready"

    def test_plan_approval_enters_writer_review_fact_auto_loop(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1", "plan_validation",
            '```json\n{"verdict": "PASS"}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1,
            plan_approved=True,
        )
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "writer"

    def test_writer_receives_current_contract(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        contract = {"round": 1, "must_cover": [{"id": "C1", "description": "test"}]}
        store.write_artifact("s1", "contract", str(contract).replace("'", '"'), round=1)
        wf = ArticleWorkflowRun(
            workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1,
            plan_approved=True,
        )
        spec = orchestrator._build_agent_spec(
            "writer", slug="s1", raw_idea="test", round=1, workflow_run=wf,
        )
        assert "Current Contract" in spec.prompt_template

    def test_contract_validator_fail_replan_then_next_decide_routes_to_validator(self, orchestrator, orchestrator_deps) -> None:
        """P0 fix: after validator FAIL, planner replan must clear stale
        plan_validation so the next decide routes to contract_validator again.
        """
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1", "plan_validation",
            '```json\n{"verdict": "FAIL", "failed_items": [{"id": "PV1", "target": "plan", "severity": "high"}]}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1,
            plan_validation_round=1,
        )

        # First decide: validation FAIL -> planner (replan)
        decision = orchestrator.decide_next_action(wf)
        assert decision.next_agent == "planner"

        # Execute the planner step (no LLM, run completes immediately)
        wf = orchestrator.step(wf, user_input="test")

        # After planner step on PLAN_READY, stale plan_validation should be cleared
        assert not store.artifact_exists("s1", "plan_validation", round=1)
        assert wf.plan_validation_round == 1

        # Second decide: contract exists, no validation -> contract_validator
        decision2 = orchestrator.decide_next_action(wf)
        assert decision2.next_agent == "contract_validator"


class TestPhase2StructuredEvaluatorOutput:
    """Phase 2: review/fact-check structured JSON blocks."""

    def test_review_fail_items_route_to_planner_rewrite(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1", "review",
            '```json\n{"verdict": "PASS", "failed_items": [{"id": "R1", "severity": "high"}]}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.REVIEW_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "checkpoint"
        assert decision.checkpoint_reason == "review_failed"
        assert decision.next_stage == ArticleStage.PLAN_READY

    def test_review_pass_routes_to_fact_checker(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1", "review",
            '```json\n{"verdict": "PASS", "failed_items": []}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.REVIEW_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "fact_checker"

    def test_fact_high_risk_routes_to_planner_until_max_rounds(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1", "fact_check",
            '```json\n{"risk_level": "high", "required_rewrite": true, "failed_items": [{"id": "F1"}]}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.FACT_CHECK_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "planner"

    def test_fact_low_risk_routes_to_finalizer(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1", "fact_check",
            '```json\n{"risk_level": "low", "required_rewrite": false, "failed_items": []}\n```\n',
            round=1,
        )
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.FACT_CHECK_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "finalizer"

    def test_fact_low_risk_with_failed_items_does_not_route_to_finalizer(
        self,
        orchestrator,
        orchestrator_deps,
    ) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact(
            "s1", "fact_check",
            (
                '```json\n{"risk_level": "low", "required_rewrite": false, '
                '"failed_items": [{"id": "FC1", "claim": "80% unsupported"}]}\n```'
            ),
            round=1,
        )
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.FACT_CHECK_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "planner"

    def test_legacy_review_markdown_parser_still_supported(self, orchestrator, orchestrator_deps) -> None:
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "review", "VERDICT: PASS\n", round=1)
        wf = ArticleWorkflowRun(workflow_run_id="w1", slug="s1", stage=ArticleStage.REVIEW_READY, round=1)
        decision = orchestrator.decide_next_action(wf)
        assert decision.action == "agent"
        assert decision.next_agent == "fact_checker"


class TestPhase3TwoModelRouting:
    """Phase 3: generation vs evaluation model roles."""

    def test_generation_role_model_applies_to_planner_writer_finalizer(self, orchestrator_deps, monkeypatch) -> None:
        from app.workflows.article.model_routing import ModelConfigStore, ModelRoutingService

        monkeypatch.setenv("AFPY_GENERATION_LLM_MODEL", "gpt-4o")
        monkeypatch.setenv("AFPY_EVALUATION_LLM_MODEL", "gpt-4.1")

        store = ModelConfigStore(orchestrator_deps["article_store"].base_dir)
        service = ModelRoutingService(store)

        cfg, _ = service.resolve("w1", "writer")
        assert cfg.model == "gpt-4o"

        cfg, _ = service.resolve("w1", "planner")
        assert cfg.model == "gpt-4o"

        cfg, _ = service.resolve("w1", "finalizer")
        assert cfg.model == "gpt-4o"

    def test_evaluation_role_model_applies_to_contract_validator_reviewer_fact_checker(self, orchestrator_deps, monkeypatch) -> None:
        from app.workflows.article.model_routing import ModelConfigStore, ModelRoutingService

        monkeypatch.setenv("AFPY_GENERATION_LLM_MODEL", "gpt-4o")
        monkeypatch.setenv("AFPY_EVALUATION_LLM_MODEL", "gpt-4.1")

        store = ModelConfigStore(orchestrator_deps["article_store"].base_dir)
        service = ModelRoutingService(store)

        cfg, _ = service.resolve("w1", "reviewer")
        assert cfg.model == "gpt-4.1"

        cfg, _ = service.resolve("w1", "fact_checker")
        assert cfg.model == "gpt-4.1"

        cfg, _ = service.resolve("w1", "contract_validator")
        assert cfg.model == "gpt-4.1"

    def test_stage_model_override_takes_precedence_over_role_model(self, orchestrator_deps, monkeypatch) -> None:
        from app.workflows.article.model_routing import (
            ModelConfig, ModelConfigStore, ModelRoutingService, WorkflowModelConfig,
        )

        monkeypatch.setenv("AFPY_GENERATION_LLM_MODEL", "gpt-4o")
        monkeypatch.setenv("AFPY_EVALUATION_LLM_MODEL", "gpt-4.1")

        store = ModelConfigStore(orchestrator_deps["article_store"].base_dir)
        service = ModelRoutingService(store)

        cfg = WorkflowModelConfig(
            workflow_run_id="w1",
            stage_model_map={"reviewer": ModelConfig(provider="openai", model="o3")},
        )
        service.save_workflow_config(cfg)

        resolved, _ = service.resolve("w1", "reviewer")
        assert resolved.model == "o3"

    def test_model_override_missing_provider_emits_fallback_event(self, orchestrator_deps, monkeypatch) -> None:
        from app.workflows.article.model_routing import ModelConfigStore, ModelRoutingService

        monkeypatch.setenv("AFPY_GENERATION_LLM_MODEL", "gpt-4o")
        store = orchestrator_deps["article_store"]
        store.write_artifact("s1", "contract", '{"round": 1}', round=1)
        store.write_artifact(
            "s1", "plan_validation",
            '```json\n{"verdict": "PASS"}\n```\n',
            round=1,
        )
        model_store = ModelConfigStore(store.base_dir)
        model_service = ModelRoutingService(model_store)
        orchestrator = ArticleOrchestrator(
            run_engine=orchestrator_deps["engine"],
            session_manager=orchestrator_deps["session_manager"],
            article_store=store,
            checkpoint_service=orchestrator_deps["checkpoint_service"],
            model_routing_service=model_service,
        )
        wf = ArticleWorkflowRun(
            workflow_run_id="w1", slug="s1", stage=ArticleStage.PLAN_READY, round=1,
            plan_approved=True,
        )
        spec = orchestrator._build_agent_spec(
            "writer", slug="s1", raw_idea="test", round=1, workflow_run=wf,
        )
        assert spec.model == "gpt-4o"

    def test_evaluation_missing_config_fails_fast_without_fallback(self, orchestrator_deps, monkeypatch) -> None:
        """P1 fix: evaluation agents fail fast when config is missing and
        fallback is not explicitly enabled."""
        from app.workflows.article.model_routing import ModelConfigStore, ModelRoutingService

        monkeypatch.setenv("AFPY_GENERATION_LLM_MODEL", "gpt-4o")
        monkeypatch.delenv("AFPY_EVALUATION_LLM_MODEL", raising=False)
        monkeypatch.delenv("AFPY_EVALUATION_FALLBACK_TO_GENERATION", raising=False)

        store = ModelConfigStore(orchestrator_deps["article_store"].base_dir)
        service = ModelRoutingService(store)

        with pytest.raises(ValueError, match="Evaluation model not configured"):
            service.resolve("w1", "reviewer")

        with pytest.raises(ValueError, match="Evaluation model not configured"):
            service.resolve("w1", "fact_checker")

        with pytest.raises(ValueError, match="Evaluation model not configured"):
            service.resolve("w1", "contract_validator")
