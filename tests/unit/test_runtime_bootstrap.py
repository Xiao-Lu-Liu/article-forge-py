from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from app.llm.base import LLMProvider, Message, ModelTurnResult, ToolCall
from app.llm.openai_compatible import OpenAICompatibleProvider
from app.runtime.bootstrap import RuntimeBootstrap
from app.runtime.models import AgentSpec, ApprovalStatus, Run, RunStatus
from app.storage.workflow_store import WorkflowStore
from app.workflows.article.models import ArticleStage, ArticleWorkflowRun, WorkflowStatus


class HumanThenDoneProvider(LLMProvider):
    def __init__(self) -> None:
        self.count = 0

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict],
        model: str | None = None,
    ) -> ModelTurnResult:
        self.count += 1
        if self.count == 1:
            return ModelTurnResult(
                tool_calls=[
                    ToolCall(
                        call_id="human-1",
                        tool_name="human_input",
                        arguments={"prompt": "Clarify the audience."},
                    )
                ],
                stop_reason="tool_call",
            )
        return ModelTurnResult(assistant_message="done", stop_reason="completed")


class PlanValidationThenDraftProvider(LLMProvider):
    def __init__(self) -> None:
        self.count = 0

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict],
        model: str | None = None,
    ) -> ModelTurnResult:
        self.count += 1
        if self.count == 1:
            return ModelTurnResult(
                tool_calls=[
                    ToolCall(
                        call_id="write-validation",
                        tool_name="fs_write",
                        arguments={
                            "path": "articles/stop-after-validation/plan-validation-v1.md",
                            "content": '```json\n{"verdict":"PASS","failed_items":[]}\n```',
                        },
                    )
                ],
                stop_reason="tool_call",
            )
        return ModelTurnResult(
            tool_calls=[
                ToolCall(
                    call_id="write-draft",
                    tool_name="fs_write",
                    arguments={
                        "path": "articles/stop-after-validation/draft-v1.md",
                        "content": "# Draft\n",
                    },
                )
            ],
            stop_reason="tool_call",
        )


def test_runtime_bootstrap_creates_default_provider_from_env(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("AFPY_LLM_API_KEY", "test-key")
    monkeypatch.setenv("AFPY_LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("AFPY_LLM_MODEL", "test-model")

    bootstrap = RuntimeBootstrap(tmp_path)

    assert isinstance(bootstrap.run_engine._llm, OpenAICompatibleProvider)


def test_runtime_bootstrap_respects_explicit_no_provider(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("AFPY_LLM_API_KEY", "test-key")

    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=None)

    assert bootstrap.run_engine._llm is None


def test_runtime_bootstrap_can_submit_human_response_to_same_run(tmp_path: Path) -> None:
    provider = HumanThenDoneProvider()
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    agent = AgentSpec(
        name="intent_clarifier",
        prompt_template="Clarify intent.",
        allowed_tools=["human_input"],
    )
    session = bootstrap.session_manager.create_session(agent_name=agent.name)
    run = bootstrap.run_engine.start_run(session, agent, "start")
    run = bootstrap.run_engine.execute_turn(run, session, agent)

    assert run.status == RunStatus.WAITING_HUMAN

    resumed = bootstrap.run_engine.resume_with_human_response(
        run,
        session,
        agent,
        "AI engineers",
    )

    assert resumed.run_id == run.run_id
    assert resumed.status == RunStatus.COMPLETED


def test_on_approved_callback_uses_actor_allowed_tools(tmp_path: Path) -> None:
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=None)
    captured = {}

    def fake_resume(run, session, agent_spec):
        captured["allowed_tools"] = agent_spec.allowed_tools
        return run

    bootstrap.run_engine.resume_run = fake_resume
    now = datetime.now(timezone.utc)
    run = Run(
        run_id="r1",
        session_id="s1",
        agent_name="reviewer",
        status=RunStatus.WAITING_APPROVAL,
        input_ref="input",
        created_at=now,
        updated_at=now,
    )
    session = bootstrap.session_manager.create_session(agent_name="reviewer")
    approval = SimpleNamespace(scope=SimpleNamespace(value="fs_write"))

    bootstrap._on_approved_callback(run, session, approval)
    assert captured["allowed_tools"] == ["fs_read", "fs_write"]


def test_on_approved_callback_consumes_saved_intent_answer(tmp_path: Path) -> None:
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=None)
    store = WorkflowStore(tmp_path)
    workflow = ArticleWorkflowRun(
        workflow_run_id="w-intent",
        slug="intent-auto-continue",
        status=WorkflowStatus.RUNNING,
        stage=ArticleStage.IDEA_RECEIVED,
        human_feedback="已确认方向，面向 Python 工程师。",
    )
    store.save_workflow_run(workflow)

    now = datetime.now(timezone.utc)
    run = Run(
        run_id="r-intent",
        session_id="s-intent",
        agent_name="intent_clarifier",
        status=RunStatus.WAITING_APPROVAL,
        input_ref="input",
        created_at=now,
        updated_at=now,
    )
    session = bootstrap.session_manager.create_session(
        agent_name="intent_clarifier",
        workflow_run_id="w-intent",
    )

    captured: dict[str, str] = {}

    def fake_resume_with_human_response(run_obj, session_obj, agent_spec, response):
        captured["response"] = response
        captured["agent_name"] = agent_spec.name
        return run_obj

    bootstrap.run_engine.resume_with_human_response = fake_resume_with_human_response
    approval = SimpleNamespace(scope=SimpleNamespace(value="fs_write"))
    bootstrap._on_approved_callback(run, session, approval)

    updated = store.load_workflow_run("w-intent")
    assert captured["response"] == "已确认方向，面向 Python 工程师。"
    assert captured["agent_name"] == "intent_clarifier"
    assert updated is not None
    assert updated.human_feedback is None


def test_on_approved_callback_auto_advances_after_fact_checker_resume(tmp_path: Path) -> None:
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=None)
    store = WorkflowStore(tmp_path)
    workflow = ArticleWorkflowRun(
        workflow_run_id="w-fact",
        slug="fact-auto-advance",
        status=WorkflowStatus.RUNNING,
        stage=ArticleStage.REVIEW_READY,
        latest_run_id="r-fact",
        current_agent="fact_checker",
    )
    store.save_workflow_run(workflow)

    now = datetime.now(timezone.utc)
    run = Run(
        run_id="r-fact",
        session_id="s-fact",
        agent_name="fact_checker",
        status=RunStatus.WAITING_APPROVAL,
        input_ref="input",
        created_at=now,
        updated_at=now,
    )
    session = bootstrap.session_manager.create_session(
        agent_name="fact_checker",
        workflow_run_id="w-fact",
    )

    def fake_resume_run(run_obj, session_obj, agent_spec):
        bootstrap.article_store.write_artifact(
            "fact-auto-advance",
            "fact_check",
            "总体风险：low\n",
            round=1,
        )
        run_obj.status = RunStatus.COMPLETED
        return run_obj

    bootstrap.run_engine.resume_run = fake_resume_run
    approval = SimpleNamespace(scope=SimpleNamespace(value="fs_write"))
    bootstrap._on_approved_callback(run, session, approval)

    updated = store.load_workflow_run("w-fact")
    assert updated is not None
    assert updated.stage == ArticleStage.FACT_CHECK_READY


def test_on_approved_callback_finalizes_planner_replan_after_fs_write_resume(tmp_path: Path) -> None:
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=None)
    store = WorkflowStore(tmp_path)
    workflow = ArticleWorkflowRun(
        workflow_run_id="w-plan",
        slug="plan-approval-resume",
        status=WorkflowStatus.RUNNING,
        stage=ArticleStage.PLAN_READY,
        round=1,
        latest_run_id="r-plan",
        current_agent="planner",
        plan_validation_round=1,
    )
    store.save_workflow_run(workflow)
    bootstrap.article_store.write_artifact("plan-approval-resume", "contract", '{"round": 1}', round=1)
    bootstrap.article_store.write_artifact(
        "plan-approval-resume",
        "plan_validation",
        '```json\n{"verdict":"FAIL","failed_items":[{"id":"PV1","target":"plan"}]}\n```',
        round=1,
    )

    now = datetime.now(timezone.utc)
    run = Run(
        run_id="r-plan",
        session_id="s-plan",
        agent_name="planner",
        status=RunStatus.WAITING_APPROVAL,
        input_ref="input",
        output_ref="plan rewritten",
        created_at=now,
        updated_at=now,
    )
    session = bootstrap.session_manager.create_session(
        agent_name="planner",
        workflow_run_id="w-plan",
    )

    def fake_resume_run(run_obj, session_obj, agent_spec):
        run_obj.status = RunStatus.COMPLETED
        return run_obj

    bootstrap.run_engine.resume_run = fake_resume_run
    approval = SimpleNamespace(scope=SimpleNamespace(value="fs_write"))
    bootstrap._on_approved_callback(run, session, approval)

    updated = store.load_workflow_run("w-plan")
    assert updated is not None
    assert updated.status == WorkflowStatus.RUNNING
    assert updated.stage == ArticleStage.PLAN_READY
    assert updated.run_history[-1].run_id == "r-plan"
    assert updated.run_history[-1].agent == "planner"
    assert not bootstrap.article_store.artifact_exists(
        "plan-approval-resume", "plan_validation", round=1
    )


def test_on_approved_callback_auto_completes_after_finalizer_resume(tmp_path: Path) -> None:
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=None)
    store = WorkflowStore(tmp_path)
    workflow = ArticleWorkflowRun(
        workflow_run_id="w-final",
        slug="final-auto-complete",
        status=WorkflowStatus.RUNNING,
        stage=ArticleStage.FACT_CHECK_READY,
        latest_run_id="r-final",
        current_agent="finalizer",
    )
    store.save_workflow_run(workflow)

    bootstrap.article_store.write_artifact(
        "final-auto-complete",
        "final",
        "# Final\n",
    )

    now = datetime.now(timezone.utc)
    run = Run(
        run_id="r-final",
        session_id="s-final",
        agent_name="finalizer",
        status=RunStatus.WAITING_APPROVAL,
        input_ref="input",
        created_at=now,
        updated_at=now,
    )
    session = bootstrap.session_manager.create_session(
        agent_name="finalizer",
        workflow_run_id="w-final",
    )

    def fake_resume_run(run_obj, session_obj, agent_spec):
        run_obj.status = RunStatus.COMPLETED
        return run_obj

    bootstrap.run_engine.resume_run = fake_resume_run
    approval = SimpleNamespace(scope=SimpleNamespace(value="fs_write"))
    bootstrap._on_approved_callback(run, session, approval)

    updated = store.load_workflow_run("w-final")
    assert updated is not None
    assert updated.status == WorkflowStatus.COMPLETED
    assert updated.stage == ArticleStage.FINAL_READY


def test_approved_required_artifact_stops_single_artifact_workflow_agent(
    tmp_path: Path,
) -> None:
    provider = PlanValidationThenDraftProvider()
    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=provider)
    store = WorkflowStore(tmp_path)
    workflow = ArticleWorkflowRun(
        workflow_run_id="w-stop",
        slug="stop-after-validation",
        status=WorkflowStatus.RUNNING,
        stage=ArticleStage.PLAN_READY,
        round=1,
        current_agent="contract_validator",
    )
    store.save_workflow_run(workflow)
    session = bootstrap.session_manager.create_session(
        agent_name="contract_validator",
        workflow_run_id="w-stop",
    )
    agent = AgentSpec(
        name="contract_validator",
        prompt_template="Validate the plan.",
        allowed_tools=["fs_read", "fs_write"],
    )

    run = bootstrap.run_engine.start_run(session, agent, "validate")
    workflow.latest_run_id = run.run_id
    store.save_workflow_run(workflow)
    run = bootstrap.run_engine.execute_turn(run, session, agent)

    assert run.status == RunStatus.WAITING_APPROVAL
    approvals = bootstrap.approval_store.list_for_run(run.run_id)
    assert len(approvals) == 1

    bootstrap.approval_service.resolve(
        approvals[0].approval_id,
        ApprovalStatus.APPROVED_ONCE,
    )

    resumed = bootstrap.state_store.load_run(run.run_id)
    updated = store.load_workflow_run("w-stop")

    assert resumed is not None
    assert resumed.status == RunStatus.COMPLETED
    assert provider.count == 1
    assert bootstrap.article_store.artifact_exists(
        "stop-after-validation",
        "plan_validation",
        round=1,
    )
    assert not bootstrap.article_store.artifact_exists(
        "stop-after-validation",
        "draft",
        round=1,
    )
    assert updated is not None
    assert updated.status == WorkflowStatus.RUNNING
    assert updated.stage == ArticleStage.PLAN_READY
    assert updated.run_history[-1].run_id == run.run_id
    assert any(
        artifact.artifact_type == "plan_validation" and artifact.run_id == run.run_id
        for artifact in updated.artifact_index
    )
