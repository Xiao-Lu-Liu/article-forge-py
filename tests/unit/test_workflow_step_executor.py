from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

from app.runtime.bootstrap import RuntimeBootstrap
from app.runtime.models import Run, RunStatus
from app.runtime.state_store import StateStore
from app.service.workflow_service import WorkflowService
from app.service.workflow_step_executor import WorkflowStepExecutor, recover_stale_workflow_step
from app.storage.article_store import ArticleStore
from app.storage.workflow_store import WorkflowStore
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.models import ArticleStage
from app.workflows.article.models import WorkflowStatus


class FakeOrchestrator:
    def __init__(self, save_progress):
        self._save_progress = save_progress

    def step(self, workflow, user_input, article_input):
        workflow.latest_run_id = "run-in-progress"
        workflow.current_agent = "intent_clarifier"
        workflow.status = WorkflowStatus.STEPPING
        self._save_progress(workflow)

        workflow.status = WorkflowStatus.RUNNING
        return workflow


class FakeRuntime:
    def __init__(self, base_dir: Path, save_progress):
        self._orchestrator = FakeOrchestrator(save_progress)
        self._article_store = ArticleStore(base_dir)
        self._checkpoint_service = CheckpointService(base_dir)

    @property
    def orchestrator(self):
        return self._orchestrator

    @property
    def article_store(self):
        return self._article_store

    @property
    def checkpoint_service(self):
        return self._checkpoint_service


class LoopOrchestrator:
    def __init__(self):
        self.calls = 0

    def step(self, workflow, user_input, article_input):
        self.calls += 1
        workflow.latest_run_id = f"run-{self.calls}"
        workflow.current_agent = f"agent-{self.calls}"
        if self.calls >= 2:
            workflow.status = WorkflowStatus.COMPLETED
        else:
            workflow.status = WorkflowStatus.RUNNING
        return workflow


class LoopRuntime:
    def __init__(self, base_dir: Path, orchestrator: LoopOrchestrator):
        self._orchestrator = orchestrator
        self._article_store = ArticleStore(base_dir)
        self._checkpoint_service = CheckpointService(base_dir)

    @property
    def orchestrator(self):
        return self._orchestrator

    @property
    def article_store(self):
        return self._article_store

    @property
    def checkpoint_service(self):
        return self._checkpoint_service


def test_workflow_step_executor_starts_background_step_and_persists_result(
    tmp_path: Path,
) -> None:
    service = WorkflowService(WorkflowStore(tmp_path))
    service.create_workflow("my-article")
    executor = WorkflowStepExecutor(
        tmp_path,
        runtime_factory=lambda save_progress: FakeRuntime(tmp_path, save_progress),
    )

    started = executor.start_step("my-article")

    assert started.status == WorkflowStatus.STEPPING

    deadline = time.time() + 2
    while time.time() < deadline:
        workflow = service.get_workflow("my-article")
        if workflow and workflow.status == WorkflowStatus.RUNNING:
            break
        time.sleep(0.01)

    workflow = service.get_workflow("my-article")
    assert workflow is not None
    assert workflow.status == WorkflowStatus.RUNNING
    assert workflow.latest_run_id == "run-in-progress"
    assert workflow.current_agent == "intent_clarifier"


def test_workflow_step_executor_can_run_until_workflow_needs_input(
    tmp_path: Path,
) -> None:
    service = WorkflowService(WorkflowStore(tmp_path))
    service.create_workflow("my-article")
    orchestrator = LoopOrchestrator()
    executor = WorkflowStepExecutor(
        tmp_path,
        runtime_factory=lambda save_progress: LoopRuntime(tmp_path, orchestrator),
    )

    executor.start_step("my-article", run_until_input=True)

    deadline = time.time() + 2
    while time.time() < deadline:
        workflow = service.get_workflow("my-article")
        if workflow and workflow.status == WorkflowStatus.COMPLETED:
            break
        time.sleep(0.01)

    workflow = service.get_workflow("my-article")
    assert workflow is not None
    assert workflow.status == WorkflowStatus.COMPLETED
    assert workflow.latest_run_id == "run-2"
    assert orchestrator.calls == 2


def test_reconcile_stale_stepping_advances_stage_after_completed_run(
    tmp_path: Path,
) -> None:
    service = WorkflowService(WorkflowStore(tmp_path))
    workflow = service.create_workflow("my-article")
    workflow.status = WorkflowStatus.STEPPING
    workflow.stage = ArticleStage.PLAN_READY
    workflow.current_agent = "writer"
    workflow.latest_run_id = "run-1"
    service.save_workflow_progress(workflow)

    state_store = StateStore(tmp_path)
    now = datetime.now(timezone.utc)
    state_store.save_run(
        Run(
            run_id="run-1",
            session_id="session-1",
            agent_name="writer",
            status=RunStatus.COMPLETED,
            input_ref="input",
            output_ref="out",
            created_at=now,
            updated_at=now,
        )
    )

    recover_stale_workflow_step(tmp_path, "my-article")

    healed = service.get_workflow("my-article")
    assert healed is not None
    assert healed.status == WorkflowStatus.RUNNING
    assert healed.stage == ArticleStage.DRAFT_READY


def test_reconcile_stale_running_step_marks_workflow_failed(
    tmp_path: Path,
) -> None:
    service = WorkflowService(WorkflowStore(tmp_path))
    workflow = service.create_workflow("my-article")
    workflow.status = WorkflowStatus.STEPPING
    workflow.stage = ArticleStage.DRAFT_READY
    workflow.current_agent = "reviewer"
    workflow.latest_run_id = "run-stale"
    service.save_workflow_progress(workflow)

    state_store = StateStore(tmp_path)
    old = datetime(2000, 1, 1, tzinfo=timezone.utc)
    state_store.save_run(
        Run(
            run_id="run-stale",
            session_id="session-1",
            agent_name="reviewer",
            status=RunStatus.RUNNING,
            input_ref="input",
            output_ref=None,
            created_at=old,
            updated_at=old,
        )
    )

    recover_stale_workflow_step(tmp_path, "my-article", stale_running_timeout_seconds=1)

    healed = service.get_workflow("my-article")
    assert healed is not None
    assert healed.status == WorkflowStatus.FAILED
    run = state_store.load_run("run-stale")
    assert run is not None
    assert run.status == RunStatus.FAILED
    assert "Stale running step recovered" in (run.last_error or "")


def test_recover_stale_step_public_api_heals_completed_run(
    tmp_path: Path,
) -> None:
    service = WorkflowService(WorkflowStore(tmp_path))
    workflow = service.create_workflow("my-article")
    workflow.status = WorkflowStatus.STEPPING
    workflow.stage = ArticleStage.IDEA_RECEIVED
    workflow.current_agent = "intent_clarifier"
    workflow.latest_run_id = "run-1"
    service.save_workflow_progress(workflow)

    now = datetime.now(timezone.utc)
    StateStore(tmp_path).save_run(
        Run(
            run_id="run-1",
            session_id="session-1",
            agent_name="intent_clarifier",
            status=RunStatus.COMPLETED,
            input_ref="input",
            output_ref="out",
            created_at=now,
            updated_at=now,
        )
    )

    recovered = WorkflowStepExecutor(tmp_path).recover_stale_step("my-article")

    assert recovered is not None
    assert recovered.status == WorkflowStatus.RUNNING
    assert recovered.stage == ArticleStage.INTENT_READY
    assert recovered.current_agent is None


def test_recover_stale_step_keeps_waiting_approval_interactive(
    tmp_path: Path,
) -> None:
    service = WorkflowService(WorkflowStore(tmp_path))
    workflow = service.create_workflow("my-article")
    workflow.status = WorkflowStatus.STEPPING
    workflow.stage = ArticleStage.INTENT_READY
    workflow.current_agent = "researcher"
    workflow.latest_run_id = "run-approval"
    service.save_workflow_progress(workflow)

    now = datetime.now(timezone.utc)
    StateStore(tmp_path).save_run(
        Run(
            run_id="run-approval",
            session_id="session-1",
            agent_name="researcher",
            status=RunStatus.WAITING_APPROVAL,
            input_ref="input",
            output_ref=None,
            created_at=now,
            updated_at=now,
        )
    )

    recovered = WorkflowStepExecutor(tmp_path).recover_stale_step("my-article")

    assert recovered is not None
    assert recovered.status == WorkflowStatus.RUNNING
    assert recovered.stage == ArticleStage.INTENT_READY
    assert recovered.current_agent == "researcher"


def test_reconcile_latest_run_progress_advances_stage_after_completed_run(
    tmp_path: Path,
) -> None:
    service = WorkflowService(WorkflowStore(tmp_path))
    workflow = service.create_workflow("my-article")
    workflow.status = WorkflowStatus.RUNNING
    workflow.stage = ArticleStage.DRAFT_READY
    workflow.current_agent = "reviewer"
    workflow.latest_run_id = "run-completed"
    service.save_workflow_progress(workflow)

    state_store = StateStore(tmp_path)
    now = datetime.now(timezone.utc)
    state_store.save_run(
        Run(
            run_id="run-completed",
            session_id="session-1",
            agent_name="reviewer",
            status=RunStatus.COMPLETED,
            input_ref="input",
            output_ref="output",
            created_at=now,
            updated_at=now,
        )
    )

    executor = WorkflowStepExecutor(tmp_path)
    executor._reconcile_latest_run_progress("my-article")

    healed = service.get_workflow("my-article")
    assert healed is not None
    assert healed.status == WorkflowStatus.RUNNING
    assert healed.stage == ArticleStage.REVIEW_READY
    assert healed.current_agent is None


def test_reconcile_latest_run_progress_finalizes_completed_planner_replan(
    tmp_path: Path,
) -> None:
    service = WorkflowService(WorkflowStore(tmp_path))
    workflow = service.create_workflow("my-article")
    workflow.status = WorkflowStatus.RUNNING
    workflow.stage = ArticleStage.PLAN_READY
    workflow.current_agent = "planner"
    workflow.latest_run_id = "run-plan"
    workflow.plan_validation_round = 1
    service.save_workflow_progress(workflow)

    bootstrap = RuntimeBootstrap(tmp_path, llm_provider=None)
    article_store = bootstrap.article_store
    article_store.write_artifact("my-article", "contract", '{"round": 1}', round=1)
    article_store.write_artifact(
        "my-article",
        "plan_validation",
        '```json\n{"verdict":"FAIL","failed_items":[{"id":"PV1","target":"plan"}]}\n```',
        round=1,
    )

    session = bootstrap.session_manager.create_session(
        agent_name="planner",
        workflow_run_id=workflow.workflow_run_id,
    )

    now = datetime.now(timezone.utc)
    StateStore(tmp_path).save_run(
        Run(
            run_id="run-plan",
            session_id=session.session_id,
            agent_name="planner",
            status=RunStatus.COMPLETED,
            input_ref="input",
            output_ref="plan rewritten",
            created_at=now,
            updated_at=now,
        )
    )

    executor = WorkflowStepExecutor(tmp_path)
    executor._reconcile_latest_run_progress("my-article")

    healed = service.get_workflow("my-article")
    assert healed is not None
    assert healed.status == WorkflowStatus.RUNNING
    assert healed.stage == ArticleStage.PLAN_READY
    assert healed.current_agent is None
    assert healed.run_history[-1].run_id == "run-plan"
    assert not article_store.artifact_exists("my-article", "plan_validation", round=1)
