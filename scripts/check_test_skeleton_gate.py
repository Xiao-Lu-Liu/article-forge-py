#!/usr/bin/env python3
"""Require task artifacts and test skeletons before implementation starts."""

from __future__ import annotations

import argparse
import sys

from app.validation.task_gate import (
    collect_task_paths,
    discover_changed_files,
    ensure_changed_files_are_covered,
    parse_task_artifact,
    validate_task_artifact,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check task artifacts and planned test skeletons."
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="Optional explicit task artifact paths. Defaults to docs/tasks/*.md",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero on any validation warning.",
    )
    args = parser.parse_args()

    task_paths = collect_task_paths(args.paths)
    changed_files = discover_changed_files()

    if not task_paths:
        if changed_files:
            print(
                "[check_test_skeleton_gate] No task artifacts found while the repo has changes.",
                file=sys.stderr,
            )
            return 1 if args.strict else 0
        print("[check_test_skeleton_gate] No task artifacts found; nothing to check.")
        return 0

    parsed_tasks = []
    warnings: list[str] = []

    for path in task_paths:
        task, errors = parse_task_artifact(path)
        if errors:
            warnings.append(f"{path}: {errors}")
            continue
        parsed_tasks.append(task)
        task_errors = validate_task_artifact(task)
        if task_errors:
            warnings.extend(task_errors)

    if parsed_tasks:
        warnings.extend(ensure_changed_files_are_covered(parsed_tasks, changed_files))

    if warnings:
        print("[check_test_skeleton_gate] Warnings:", file=sys.stderr)
        for warning in warnings:
            print(f"  - {warning}", file=sys.stderr)
        if args.strict:
            return 1
        return 0

    print("[check_test_skeleton_gate] OK: task artifacts and test skeletons are ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
