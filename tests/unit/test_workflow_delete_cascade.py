from pathlib import Path

from app.service.workflow_service import WorkflowService
from app.storage.article_store import ArticleStore
from app.storage.workflow_store import WorkflowStore
from app.workflows.article.checkpoint import CheckpointService
from app.workflows.article.input import ArticleWorkflowInput
from app.workflows.article.models import RunHistoryEntry, ArticleStage, WorkflowStatus


def test_delete_workflow_removes_related_runtime_and_article_files(tmp_path: Path) -> None:
    base = tmp_path
    workflow_store = WorkflowStore(base)
    article_store = ArticleStore(base)
    checkpoint_service = CheckpointService(base)
    service = WorkflowService(workflow_store, article_store, checkpoint_service)

    input_data = ArticleWorkflowInput(slug="删除测试", raw_idea="测试想法")
    workflow = service.create_workflow(input_data)
    workflow.latest_run_id = "run-1"
    workflow.status = WorkflowStatus.RUNNING
    workflow.run_history = [
        RunHistoryEntry(
            stage=ArticleStage.IDEA_RECEIVED,
            round=1,
            agent="writer",
            run_id="run-1",
            session_id="session-1",
            produced_artifacts=["intent.md"],
        )
    ]
    workflow.session_index = {"writer": "session-1"}
    workflow_store.save_workflow_run(workflow)

    # Article artifacts (canonical path).
    (base / "articles" / "删除测试").mkdir(parents=True, exist_ok=True)
    (base / "articles" / "删除测试" / "intent.md").write_text("x", encoding="utf-8")

    # Runtime traces.
    (base / "runs" / "run-1").mkdir(parents=True, exist_ok=True)
    (base / "runs" / "run-1" / "run.json").write_text("{}", encoding="utf-8")
    (base / "events" / "run-1").mkdir(parents=True, exist_ok=True)
    (base / "events" / "run-1" / "events.jsonl").write_text("", encoding="utf-8")
    (base / "sessions" / "session-1").mkdir(parents=True, exist_ok=True)
    (base / "sessions" / "session-1" / "session.json").write_text("{}", encoding="utf-8")
    (base / "approvals").mkdir(parents=True, exist_ok=True)
    (base / "approvals" / "a1.json").write_text(
        '{"approval_id":"a1","run_id":"run-1","session_id":"session-1"}',
        encoding="utf-8",
    )

    assert service.delete_workflow("删除测试") is True

    assert workflow_store.load_by_slug("删除测试") is None
    assert workflow_store.load_workflow_input("删除测试") is None
    assert not (base / "articles" / "删除测试").exists()
    assert not (base / "runs" / "run-1").exists()
    assert not (base / "events" / "run-1").exists()
    assert not (base / "sessions" / "session-1").exists()
    assert not (base / "approvals" / "a1.json").exists()
