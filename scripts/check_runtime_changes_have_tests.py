#!/usr/bin/env python3
"""Require test changes when high-risk runtime files change."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
HIGH_RISK_FILES = {
    "app/runtime/run_lifecycle.py",
    "app/runtime/run_engine.py",
    "app/runtime/session_manager.py",
    "app/runtime/state_store.py",
    "app/runtime/event_store.py",
}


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

    # Fallback for repos without a HEAD yet.
    return git_diff_name_only("--cached") | git_diff_name_only()


def main() -> int:
    changed_files = discover_changed_files()
    if not changed_files:
        print(
            "[check_runtime_changes_have_tests] No git diff detected; nothing to check."
        )
        return 0

    changed_high_risk = sorted(path for path in changed_files if path in HIGH_RISK_FILES)
    if not changed_high_risk:
        print(
            "[check_runtime_changes_have_tests] OK: no high-risk runtime files changed."
        )
        return 0

    changed_tests = sorted(path for path in changed_files if path.startswith("tests/"))
    if changed_tests:
        print(
            "[check_runtime_changes_have_tests] OK: high-risk runtime files changed "
            "and tests were updated."
        )
        return 0

    print(
        "[check_runtime_changes_have_tests] High-risk runtime files changed without "
        "any test updates:",
        file=sys.stderr,
    )
    for path in changed_high_risk:
        print(f"  - {path}", file=sys.stderr)
    print("Expected at least one changed file under tests/.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
