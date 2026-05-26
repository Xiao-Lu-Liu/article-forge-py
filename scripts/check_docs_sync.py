#!/usr/bin/env python3
"""Warn or fail when high-risk code changes do not touch companion docs."""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class DocsSyncRule:
    """Maps a set of code paths to a required set of doc paths."""

    name: str
    triggers: tuple[str, ...]
    required_any_of: tuple[str, ...]


RULES = (
    DocsSyncRule(
        name="runtime-core",
        triggers=("app/runtime/",),
        required_any_of=("SPEC.md", "PLAN.md", "docs/design/"),
    ),
    DocsSyncRule(
        name="workflow",
        triggers=("app/workflows/",),
        required_any_of=("SPEC.md", "PLAN.md", "docs/design/"),
    ),
    DocsSyncRule(
        name="validator-flow",
        triggers=("docs/validation/",),
        required_any_of=(
            "docs/validation/acceptance-validator.md",
            "docs/validation/report-template.md",
            "PLAN.md",
        ),
    ),
    DocsSyncRule(
        name="scripts-checks",
        triggers=("scripts/check_",),
        required_any_of=("CLAUDE.md", "SPEC.md"),
    ),
    DocsSyncRule(
        name="task-template",
        triggers=("docs/templates/",),
        required_any_of=("CLAUDE.md", "docs/templates/"),
    ),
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
    return {line.strip() for line in completed.stdout.splitlines() if line.strip()}


def discover_changed_files() -> set[str]:
    """Return staged + unstaged changes compared with HEAD when available."""
    changed = git_diff_name_only("HEAD")
    if changed:
        return changed
    return git_diff_name_only("--cached") | git_diff_name_only()


def path_matches(path: str, prefix: str) -> bool:
    """Return True when a changed file path falls under a trigger prefix."""
    return path == prefix or path.startswith(prefix)


def docs_present(changed_files: set[str], prefixes: tuple[str, ...]) -> bool:
    """Return True if any changed file satisfies the required doc prefixes."""
    return any(
        path_matches(changed_file, prefix)
        for changed_file in changed_files
        for prefix in prefixes
    )


def trigger_present(changed_files: set[str], prefixes: tuple[str, ...]) -> bool:
    """Return True if any changed file satisfies the trigger prefixes."""
    return any(
        path_matches(changed_file, prefix)
        for changed_file in changed_files
        for prefix in prefixes
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check that high-risk code changes have companion doc changes."
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero when docs sync warnings are found.",
    )
    args = parser.parse_args()

    changed_files = discover_changed_files()
    if not changed_files:
        print("[check_docs_sync] No git diff detected; nothing to check.")
        return 0

    warnings: list[str] = []
    for rule in RULES:
        if not trigger_present(changed_files, rule.triggers):
            continue
        if docs_present(changed_files, rule.required_any_of):
            continue
        warnings.append(
            f"{rule.name}: changed {rule.triggers} but none of "
            f"{rule.required_any_of} were updated"
        )

    if warnings:
        print("[check_docs_sync] Docs sync warnings:", file=sys.stderr)
        for warning in warnings:
            print(f"  - {warning}", file=sys.stderr)
        if args.strict:
            return 1
        return 0

    print("[check_docs_sync] OK: changed code paths have companion doc updates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
