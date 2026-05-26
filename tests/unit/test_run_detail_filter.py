from datetime import datetime, timezone
from pathlib import Path

from app.runtime.models import Run, Session, SessionStatus
from app.ui.pages.run_detail import _filter_runs_linked_to_existing_workflows
from app.workflows.article.models import ArticleWorkflowRun


class _RuntimeStub:
    def __init__(self, sessions: dict[str, Session]) -> None:
        self._sessions = sessions

    def get_session(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)


class _WorkflowStub:
    def __init__(self, workflows: list[ArticleWorkflowRun]) -> None:
        self._workflows = workflows

    def list_workflows(self) -> list[ArticleWorkflowRun]:
        return self._workflows


def _make_run(run_id: str, session_id: str) -> Run:
    now = datetime.now(timezone.utc)
    return Run(
        run_id=run_id,
        session_id=session_id,
        agent_name="writer",
        created_at=now,
        updated_at=now,
    )


def _make_session(session_id: str, workflow_run_id: str | None) -> Session:
    now = datetime.now(timezone.utc)
    return Session(
        session_id=session_id,
        agent_name="writer",
        workflow_run_id=workflow_run_id,
        status=SessionStatus.ACTIVE,
        created_at=now,
        updated_at=now,
    )


def _make_workflow(workflow_run_id: str, slug: str) -> ArticleWorkflowRun:
    now = datetime.now(timezone.utc)
    return ArticleWorkflowRun(
        workflow_run_id=workflow_run_id,
        slug=slug,
        created_at=now,
        updated_at=now,
    )


def test_run_detail_filters_orphan_runs() -> None:
    runs = [
        _make_run("run-keep", "session-keep"),
        _make_run("run-orphan", "session-orphan"),
        _make_run("run-no-workflow", "session-no-workflow"),
    ]
    runtime = _RuntimeStub(
        {
            "session-keep": _make_session("session-keep", "wf-1"),
            "session-orphan": _make_session("session-orphan", "wf-missing"),
            "session-no-workflow": _make_session("session-no-workflow", None),
        }
    )
    workflows = _WorkflowStub([_make_workflow("wf-1", "保留文章")])

    filtered = _filter_runs_linked_to_existing_workflows(runtime, workflows, runs)

    assert [run.run_id for run in filtered] == ["run-keep"]
