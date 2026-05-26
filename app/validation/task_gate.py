"""Task artifact parsing and test-skeleton gate helpers."""

from __future__ import annotations

import ast
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.validation.contracts import REPO_ROOT
from app.validation.parsers import parse_report_frontmatter


TASKS_DIR = REPO_ROOT / "docs" / "tasks"
REQUIRED_TASK_FIELDS = (
    "task_id",
    "milestone",
    "title",
    "status",
    "pre_implementation_gate",
    "in_scope_files",
    "planned_tests",
)
ALLOWED_TASK_STATUSES = {"planned", "in_progress", "done"}
ALLOWED_GATE_VALUES = {"full", "lite", "skip"}


@dataclass(frozen=True)
class TaskArtifact:
    """One machine-readable task artifact used by the pre-implementation gate."""

    path: Path
    task_id: str
    milestone: str
    title: str
    status: str
    pre_implementation_gate: str
    in_scope_files: tuple[str, ...]
    planned_tests: tuple[str, ...]


@dataclass(frozen=True)
class TestSkeletonStatus:
    """Status for one planned test function."""

    test_name: str
    exists: bool
    is_skeleton: bool


def git_diff_name_only(*args: str) -> set[str]:
    """Return changed files from a git diff invocation, relative to repo root."""
    completed = subprocess.run(
        ["git", "diff", "--name-only", *args],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        return set()
    return {
        line.strip()
        for line in completed.stdout.splitlines()
        if line.strip()
    }


def discover_changed_files() -> set[str]:
    """Return staged + unstaged changes compared with HEAD when available."""
    changed = git_diff_name_only("HEAD")
    if changed:
        return changed
    return git_diff_name_only("--cached") | git_diff_name_only()


def parse_task_artifact(path: Path) -> tuple[TaskArtifact | None, list[str]]:
    """Parse one task artifact from YAML frontmatter markdown."""
    report = parse_report_frontmatter(path.read_text(encoding="utf-8"))
    errors: list[str] = []
    if not report:
        return None, ["missing or invalid YAML frontmatter"]

    missing = [field for field in REQUIRED_TASK_FIELDS if field not in report]
    if missing:
        errors.append(f"missing fields: {missing}")

    if report.get("status") not in ALLOWED_TASK_STATUSES:
        errors.append(f"invalid status: {report.get('status')}")
    if report.get("pre_implementation_gate") not in ALLOWED_GATE_VALUES:
        errors.append(
            f"invalid pre_implementation_gate: {report.get('pre_implementation_gate')}"
        )

    in_scope_files = report.get("in_scope_files", [])
    planned_tests = report.get("planned_tests", [])
    if not isinstance(in_scope_files, list) or not all(isinstance(item, str) for item in in_scope_files):
        errors.append("in_scope_files must be a list[str]")
    if not isinstance(planned_tests, list) or not all(isinstance(item, str) for item in planned_tests):
        errors.append("planned_tests must be a list[str]")

    if errors:
        return None, errors

    task = TaskArtifact(
        path=path,
        task_id=report["task_id"],
        milestone=report["milestone"],
        title=report["title"],
        status=report["status"],
        pre_implementation_gate=report["pre_implementation_gate"],
        in_scope_files=tuple(in_scope_files),
        planned_tests=tuple(planned_tests),
    )
    return task, []


def collect_task_paths(explicit_paths: list[str]) -> list[Path]:
    """Return task artifacts to validate."""
    if explicit_paths:
        return [Path(path).resolve() for path in explicit_paths]
    if not TASKS_DIR.exists():
        return []
    return sorted(
        path
        for path in TASKS_DIR.glob("*.md")
        if path.name not in {"README.md", "task-template.md"}
    )


def discover_test_nodes(tests_dir: Path) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    """Return all test function AST nodes indexed by function name."""
    discovered: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for path in tests_dir.rglob("test_*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                discovered[node.name] = node
    return discovered


def _is_pytest_skip_call(node: ast.stmt) -> bool:
    if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
        return False
    call = node.value
    if isinstance(call.func, ast.Attribute):
        return isinstance(call.func.value, ast.Name) and call.func.value.id == "pytest" and call.func.attr == "skip"
    if isinstance(call.func, ast.Name):
        return call.func.id == "skip"
    return False


def is_test_skeleton(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return True when the function body is still an allowed stub."""
    body = list(node.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        body = body[1:]
    if len(body) != 1:
        return False

    stmt = body[0]
    if isinstance(stmt, ast.Pass):
        return True
    if _is_pytest_skip_call(stmt):
        return True
    if isinstance(stmt, ast.Assert):
        return isinstance(stmt.test, ast.Constant) and stmt.test.value is True
    return False


def collect_test_skeleton_statuses(task: TaskArtifact) -> list[TestSkeletonStatus]:
    """Return existence/skeleton status for each planned test in one task artifact."""
    test_nodes = discover_test_nodes(REPO_ROOT / "tests")
    statuses: list[TestSkeletonStatus] = []
    for test_name in task.planned_tests:
        node = test_nodes.get(test_name)
        statuses.append(
            TestSkeletonStatus(
                test_name=test_name,
                exists=node is not None,
                is_skeleton=is_test_skeleton(node) if node is not None else False,
            )
        )
    return statuses


def validate_task_artifact(task: TaskArtifact) -> list[str]:
    """Return validation errors for one parsed task artifact."""
    errors: list[str] = []
    if task.pre_implementation_gate == "skip":
        return errors

    for file_ref in task.in_scope_files:
        if not (REPO_ROOT / file_ref).exists():
            errors.append(f"{task.path.name}: in-scope file does not exist: {file_ref}")

    statuses = collect_test_skeleton_statuses(task)
    for status in statuses:
        if not status.exists:
            errors.append(f"{task.path.name}: planned test missing: {status.test_name}")
        elif not status.is_skeleton:
            errors.append(
                f"{task.path.name}: planned test is not a skeleton stub: {status.test_name}"
            )

    return errors


def changed_production_files(changed_files: set[str]) -> set[str]:
    """Return changed non-test Python files under app/."""
    return {
        path
        for path in changed_files
        if path.startswith("app/") and path.endswith(".py")
    }


def ensure_changed_files_are_covered(tasks: list[TaskArtifact], changed_files: set[str]) -> list[str]:
    """Return errors when changed production files are not covered by a task artifact."""
    prod_files = changed_production_files(changed_files)
    if not prod_files:
        return []

    covered = {file_ref for task in tasks if task.pre_implementation_gate != "skip" for file_ref in task.in_scope_files}
    missing = sorted(prod_files - covered)
    if not missing:
        return []
    return [
        "changed production files are not covered by any task artifact: "
        + ", ".join(missing)
    ]
