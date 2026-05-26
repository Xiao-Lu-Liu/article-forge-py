"""Unit tests for the pre-implementation task gate."""

from __future__ import annotations

from pathlib import Path

from app.validation.task_gate import (
    TaskArtifact,
    changed_production_files,
    ensure_changed_files_are_covered,
    parse_task_artifact,
    validate_task_artifact,
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_task_artifact_requires_frontmatter_fields(tmp_path: Path) -> None:
    task_path = _write(
        tmp_path / "task.md",
        "---\n"
        "task_id: TASK-M2-001\n"
        "milestone: M2\n"
        "title: Example\n"
        "---\n",
    )

    task, errors = parse_task_artifact(task_path)

    assert task is None
    assert any("missing fields" in error for error in errors)


def test_changed_production_files_filters_to_app_python_files() -> None:
    changed = {
        "app/runtime/run_engine.py",
        "tests/unit/test_run_engine.py",
        "docs/design/m2-tooling-approval.md",
        "app/runtime/readme.txt",
    }

    assert changed_production_files(changed) == {"app/runtime/run_engine.py"}


def test_ensure_changed_files_are_covered_reports_missing_file() -> None:
    task = TaskArtifact(
        path=Path("docs/tasks/task.md"),
        task_id="TASK-M2-001",
        milestone="M2",
        title="Example",
        status="planned",
        pre_implementation_gate="full",
        in_scope_files=("app/runtime/tool_router.py",),
        planned_tests=("test_example",),
    )

    errors = ensure_changed_files_are_covered(
        [task],
        {"app/runtime/run_engine.py", "tests/unit/test_task_gate.py"},
    )

    assert len(errors) == 1
    assert "app/runtime/run_engine.py" in errors[0]


def test_validate_task_artifact_detects_missing_scope_and_test() -> None:
    task = TaskArtifact(
        path=Path("docs/tasks/task.md"),
        task_id="TASK-M2-002",
        milestone="M2",
        title="Example",
        status="planned",
        pre_implementation_gate="full",
        in_scope_files=("app/runtime/does_not_exist.py",),
        planned_tests=("test_missing_stub",),
    )

    errors = validate_task_artifact(task)

    assert any("in-scope file does not exist" in error for error in errors)
    assert any("planned test missing" in error for error in errors)


def test_validate_task_artifact_accepts_skip_gate_without_skeletons() -> None:
    task = TaskArtifact(
        path=Path("docs/tasks/task.md"),
        task_id="TASK-M2-003",
        milestone="M2",
        title="Rename only",
        status="planned",
        pre_implementation_gate="skip",
        in_scope_files=("app/runtime/run_engine.py",),
        planned_tests=(),
    )

    assert validate_task_artifact(task) == []
