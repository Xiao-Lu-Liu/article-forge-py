"""Freeze detection logic for test intent and acceptance tests.

This module provides shared utilities for detecting whether frozen layers
(test intents or acceptance tests) have been modified without proper
change requests or justifications.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from app.validation.contracts import REPO_ROOT
from app.validation.test_intent import (
    ACCEPTANCE_TESTS_DIR,
    CHANGE_REQUESTS_DIR,
    TESTING_DIR,
)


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


def changed_test_intents() -> set[str]:
    """Return changed test intent files (docs/testing/*.yaml)."""
    changed = discover_changed_files()
    return {f for f in changed if f.startswith("docs/testing/") and f.endswith(".yaml")}


def changed_acceptance_tests() -> set[str]:
    """Return changed acceptance test files (tests/acceptance/*.py)."""
    changed = discover_changed_files()
    return {f for f in changed if f.startswith("tests/acceptance/") and f.endswith(".py")}


def changed_app_files() -> set[str]:
    """Return changed production code files (app/**/*.py)."""
    changed = discover_changed_files()
    return {f for f in changed if f.startswith("app/") and f.endswith(".py")}


def has_change_request_for(task_id: str) -> bool:
    """Check if a change request exists for the given task_id.

    Change requests live in docs/testing/change-requests/ and are named
    with the pattern <task_id>-*.md.

    Note: Path.glob() uses glob syntax, not regex.
    We use <task_id>-*.md directly since task_id is already a simple identifier.
    """
    if not CHANGE_REQUESTS_DIR.exists():
        return False

    # Path.glob() uses glob syntax - * matches any characters, no escaping needed
    pattern = f"{task_id}-*.md"
    return bool(list(CHANGE_REQUESTS_DIR.glob(pattern)))


def parse_justification_block(path: Path) -> dict[str, str] | None:
    """Parse a # justification: block from a Python file.

    Returns a dict with keys: reason, design_id, is_design_change.
    Returns None if no justification block is found.
    """
    text = path.read_text(encoding="utf-8")

    # Look for "# justification:" (with optional space after #) followed by indented key: value pairs
    # The block starts with "# justification:" and continues with "#   key: value" lines
    match = re.search(
        r"#\s*justification:\s*\n((?:#\s+\w+:\s+.*\n)+)", text
    )
    if not match:
        return None

    block = match.group(1)
    result: dict[str, str] = {}

    for line in block.splitlines():
        m = re.match(r"#\s+(\w+):\s+(.*)", line)
        if m:
            key, value = m.group(1), m.group(2).strip()
            if key == "is_design_change":
                result[key] = value.lower() in ("true", "yes", "1")
            else:
                result[key] = value

    if "reason" not in result:
        return None

    return result


def has_valid_justification(path: Path) -> bool:
    """Check if the acceptance test file has a valid justification block."""
    return parse_justification_block(path) is not None


def acceptance_test_files() -> list[Path]:
    """Return all acceptance test files under tests/acceptance/."""
    if not ACCEPTANCE_TESTS_DIR.exists():
        return []
    return sorted(ACCEPTANCE_TESTS_DIR.glob("test_*.py"))
