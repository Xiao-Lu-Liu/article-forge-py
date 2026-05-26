"""Background execution for workflow steps.

The Streamlit UI should start a workflow step and return immediately. This
executor owns the in-process background thread that performs the blocking LLM
work while workflow/run state is persisted for observation from the UI.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol

from app.runtime.bootstrap import RuntimeBootstrap
from app.runtime.models import RunStatus
from app.runtime.state_store import StateStore
from app.service.workflow_service import WorkflowService
from app.storage.workflow_store import WorkflowStore
from app.workflows.article.spec import STAGE_TO_ACTOR
from app.workflows.article.input import ArticleWorkflowInput
from app.workflows.article.models import ArticleWorkflowRun, WorkflowStatus
from app.workflows.article.stages import get_allowed_next_stages


def recover_stale_workflow_step(
    base_dir: Path,
    slug: str,
    stale_running_timeout_seconds: int = 120,
) -> ArticleWorkflowRun | None:
    """Recover a stale STEPPING workflow based on persisted run/workflow state."""
    _reconcile_stale_stepping(
        base_dir=base_dir,
        slug=slug,
        stale_running_timeout_seconds=stale_running_timeout_seconds,
    )
    return WorkflowService(WorkflowStore(base_dir)).get_workflow(slug)


def _reconcile_stale_stepping(
    base_dir: Path,
    slug: str,
    stale_running_timeout_seconds: int,
) -> None:
    """Heal stale stepping state when run already reached terminal status."""
    service = WorkflowService(WorkflowStore(base_dir))
    workflow = service.get_workflow(slug)
    if workflow is None or workflow.status != WorkflowStatus.STEPPING:
        return
    if not workflow.latest_run_id:
        return

    run = StateStore(base_dir).load_run(workflow.latest_run_id)
    if run is None:
        return

    if run.status in (RunStatus.WAITING_APPROVAL, RunStatus.WAITING_HUMAN):
        workflow.status = WorkflowStatus.RUNNING
        service.save_workflow_progress(workflow)
        return

    if run.status == RunStatus.RUNNING:
        age_seconds = (datetime.now(timezone.utc) - run.updated_at).total_seconds()
        if age_seconds > stale_running_timeout_seconds:
            run.status = RunStatus.FAILED
            run.last_error = (
                "Stale running step recovered: no active worker in this process "
                f"for {int(age_seconds)}s."
            )
            run.updated_at = datetime.now(timezone.utc)
            StateStore(base_dir).save_run(run)
            service.fail_stepping_workflow(
                slug,
                f"Recovered stale step: run {run.run_id} was running with no worker for {int(age_seconds)}s.",
            )
        return

    if run.status == RunStatus.COMPLETED:
        current_actor = STAGE_TO_ACTOR.get(workflow.stage.value)
        if current_actor == run.agent_name:
            next_stages = get_allowed_next_stages(workflow.stage)
            if len(next_stages) == 1:
                workflow.stage = next(iter(next_stages))
        workflow.status = WorkflowStatus.RUNNING
        workflow.current_agent = None
        service.save_workflow_progress(workflow)
        return

    if run.status in (RunStatus.FAILED, RunStatus.CANCELLED):
        service.fail_stepping_workflow(
            slug,
            f"Background workflow step failed: run {run.run_id} ended as {run.status.value}.",
        )


class WorkflowRuntime(Protocol):
    @property
    def orchestrator(self):
        ...

    @property
    def session_manager(self):
        ...

    @property
    def article_store(self):
        ...

    @property
    def checkpoint_service(self):
        ...


class WorkflowStepExecutor:
    """Starts one background workflow step per workflow slug."""

    def __init__(
        self,
        base_dir: Path,
        runtime_factory: Callable[[Callable[[ArticleWorkflowRun], None]], WorkflowRuntime] | None = None,
        stale_running_timeout_seconds: int = 120,
    ) -> None:
        self._base_dir = base_dir
        self._runtime_factory = runtime_factory
        self._stale_running_timeout_seconds = stale_running_timeout_seconds
        self._lock = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}

    def start_step(
        self,
        slug: str,
        user_input: str = "",
        article_input: ArticleWorkflowInput | None = None,
        run_until_input: bool = False,
    ) -> ArticleWorkflowRun:
        """Mark a workflow as stepping and execute it in a background thread."""
        with self._lock:
            self._reconcile_latest_run_progress(slug)
            existing = self._threads.get(slug)
            if existing and existing.is_alive():
                raise ValueError(f"Workflow step is already running: {slug}")

            service = self._build_service()
            workflow = service.begin_workflow_step(slug)
            thread = threading.Thread(
                target=self._run_step,
                args=(slug, user_input, article_input, run_until_input),
                name=f"workflow-step-{slug}",
                daemon=True,
            )
            self._threads[slug] = thread
            thread.start()

        return workflow

    def is_running(self, slug: str) -> bool:
        with self._lock:
            thread = self._threads.get(slug)
            return bool(thread and thread.is_alive())

    def recover_stale_step(self, slug: str) -> ArticleWorkflowRun | None:
        """Attempt to heal a STEPPING workflow that has no active worker."""
        with self._lock:
            thread = self._threads.get(slug)
            if thread and thread.is_alive():
                return self._build_service().get_workflow(slug)
            _reconcile_stale_stepping(
                base_dir=self._base_dir,
                slug=slug,
                stale_running_timeout_seconds=self._stale_running_timeout_seconds,
            )
            return self._build_service().get_workflow(slug)

    def _run_step(
        self,
        slug: str,
        user_input: str,
        article_input: ArticleWorkflowInput | None,
        run_until_input: bool,
    ) -> None:
        service = self._build_service()

        def save_progress(workflow_run: ArticleWorkflowRun) -> None:
            self._build_service().save_workflow_progress(workflow_run)

        try:
            bootstrap = self._build_runtime(save_progress)
            service = WorkflowService(
                WorkflowStore(self._base_dir),
                bootstrap.article_store,
                bootstrap.checkpoint_service,
            )
            next_user_input = user_input
            for _ in range(20):
                service.execute_stepping_workflow(
                    slug,
                    bootstrap.orchestrator.step,
                    next_user_input,
                    article_input,
                )
                if not run_until_input:
                    break
                if not self._can_continue(slug):
                    break
                service.begin_workflow_step(slug)
                next_user_input = ""
        except Exception as exc:
            service.fail_stepping_workflow(
                slug,
                f"Background workflow step failed: {type(exc).__name__}: {exc}",
            )
        finally:
            _reconcile_stale_stepping(
                base_dir=self._base_dir,
                slug=slug,
                stale_running_timeout_seconds=self._stale_running_timeout_seconds,
            )
            with self._lock:
                self._threads.pop(slug, None)

    def _build_service(self) -> WorkflowService:
        return WorkflowService(WorkflowStore(self._base_dir))

    def _build_runtime(
        self,
        save_progress: Callable[[ArticleWorkflowRun], None],
    ) -> WorkflowRuntime:
        if self._runtime_factory:
            return self._runtime_factory(save_progress)
        return RuntimeBootstrap(
            self._base_dir,
            workflow_progress_callback=save_progress,
        )

    def _can_continue(self, slug: str) -> bool:
        service = self._build_service()
        workflow = service.get_workflow(slug)
        if workflow is None:
            return False
        if workflow.status in (
            WorkflowStatus.BLOCKED,
            WorkflowStatus.COMPLETED,
            WorkflowStatus.FAILED,
            WorkflowStatus.STEPPING,
            WorkflowStatus.WAITING_HUMAN,
            WorkflowStatus.WAITING_CHECKPOINT,
        ):
            return False
        if workflow.latest_run_id:
            run = StateStore(self._base_dir).load_run(workflow.latest_run_id)
            if run and run.status in (
                RunStatus.WAITING_APPROVAL,
                RunStatus.WAITING_HUMAN,
                RunStatus.FAILED,
                RunStatus.CANCELLED,
            ):
                return False
        return workflow.status == WorkflowStatus.RUNNING

    def _reconcile_latest_run_progress(self, slug: str) -> None:
        """Align workflow stage with latest completed run before starting a new step."""
        service = self._build_service()
        workflow = service.get_workflow(slug)
        if workflow is None or not workflow.latest_run_id:
            return

        run = StateStore(self._base_dir).load_run(workflow.latest_run_id)
        if run is None:
            return

        if run.status == RunStatus.COMPLETED:
            if not any(item.run_id == run.run_id for item in workflow.run_history):
                runtime = self._build_runtime(self._build_service().save_workflow_progress)
                session = runtime.session_manager.get_session(run.session_id)
                if session is not None:
                    next_stage = runtime.orchestrator.infer_next_stage_after_completed_run(
                        workflow,
                        run,
                    )
                    workflow = runtime.orchestrator.finalize_completed_agent_run(
                        workflow_run=workflow,
                        run=run,
                        session=session,
                        next_stage=next_stage,
                    )
                    workflow.current_agent = None
                    service.save_workflow_progress(workflow)
                    return

            current_actor = STAGE_TO_ACTOR.get(workflow.stage.value)
            if current_actor == run.agent_name:
                next_stages = get_allowed_next_stages(workflow.stage)
                if len(next_stages) == 1:
                    workflow.stage = next(iter(next_stages))
            if workflow.status == WorkflowStatus.STEPPING:
                workflow.status = WorkflowStatus.RUNNING
            workflow.current_agent = None
            service.save_workflow_progress(workflow)
