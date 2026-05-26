from pathlib import Path

from app.storage.workflow_store import WorkflowStore
from app.workflows.article.models import ArticleStage, ArticleWorkflowRun, WorkflowStatus


def test_load_workflow_run_returns_none_for_corrupted_json(tmp_path: Path) -> None:
    store = WorkflowStore(tmp_path)
    bad_id = "broken-run"
    path = tmp_path / "workflows" / f"{bad_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")

    assert store.load_workflow_run(bad_id) is None


def test_load_by_slug_returns_none_when_target_run_file_is_corrupted(tmp_path: Path) -> None:
    store = WorkflowStore(tmp_path)
    workflow = ArticleWorkflowRun(
        workflow_run_id="run-1",
        slug="my-flow",
        status=WorkflowStatus.RUNNING,
        stage=ArticleStage.IDEA_RECEIVED,
    )
    store.save_workflow_run(workflow)

    run_path = tmp_path / "workflows" / "run-1.json"
    run_path.write_text("", encoding="utf-8")

    assert store.load_by_slug("my-flow") is None
