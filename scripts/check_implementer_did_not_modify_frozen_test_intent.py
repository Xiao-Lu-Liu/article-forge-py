#!/usr/bin/env python3
"""Check that frozen test intents are not modified without a change request.

Gate 3: Ensures that when an implementer modifies both app/ code and
docs/testing/*.yaml files, a change request exists to justify the modification.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from app.validation.freeze import (
    changed_app_files,
    changed_test_intents,
    has_change_request_for,
)
from app.validation.test_intent import parse_test_intents_dir


# Pattern to extract task_id from a test intent file path
# e.g., docs/testing/m3-review-retry-test-intent.yaml -> TASK-M3-REVIEW-RETRY
TASK_ID_FROM_PATH_RE = re.compile(
    r"docs/testing/([a-z]+-[a-z]+-[a-z]+)-test-intent\.yaml"
)


def task_id_from_path(path: str) -> str | None:
    """Extract task_id from a test intent file path.

    This is a heuristic - the real task_id is in the YAML content.
    We use the filename as a fallback when we can't parse the YAML.
    """
    match = TASK_ID_FROM_PATH_RE.search(path)
    if match:
        groups = match.groups()
        if len(groups) == 1:
            filename_part = groups[0]
            # Convert kebab-case to uppercase with TASK prefix
            # e.g., m3-review-retry -> TASK-M3-REVIEW-RETRY
            return f"TASK-{filename_part.upper()}"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check that frozen test intents are not modified without change request."
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero on any warning.",
    )
    args = parser.parse_args()

    app_changed = changed_app_files()
    test_intents_changed = changed_test_intents()

    if not app_changed:
        print(
            "[check_implementer_did_not_modify_frozen_test_intent] "
            "No app/ files changed; nothing to check."
        )
        return 0

    if not test_intents_changed:
        print(
            "[check_implementer_did_not_modify_frozen_test_intent] "
            "No test intents changed; no change request needed."
        )
        return 0

    # Both app/ and docs/testing/ changed - need to check for change requests
    intents, parse_errors = parse_test_intents_dir()

    if parse_errors:
        print(
            "[check_implementer_did_not_modify_frozen_test_intent] "
            "Test intent parse errors (cannot proceed):",
            file=sys.stderr,
        )
        for err in parse_errors.values():
            print(f"  - {err}", file=sys.stderr)
        return 1

    missing_change_requests: list[str] = []

    for intent in intents:
        relative_intent_path = intent.path.relative_to(intent.path.parents[2]).as_posix()
        if relative_intent_path in test_intents_changed:
            # This intent file was modified
            if not has_change_request_for(intent.task_id):
                missing_change_requests.append(
                    f"{intent.path}: no change request found for {intent.task_id}"
                )

    # Also check for intents where we couldn't parse the task_id
    # but the file was modified - use filename heuristic
    for changed_path in test_intents_changed:
        # Check if we already handled this via parse_test_intents_dir
        found = False
        for intent in intents:
            if str(intent.path) == changed_path:
                found = True
                break
        if not found:
            # Try heuristic extraction
            task_id = task_id_from_path(changed_path)
            if task_id and not has_change_request_for(task_id):
                missing_change_requests.append(
                    f"{changed_path}: no change request found for {task_id}"
                )

    if missing_change_requests:
        print(
            "[check_implementer_did_not_modify_frozen_test_intent] "
            "Frozen test intent modified without change request:",
            file=sys.stderr,
        )
        for msg in missing_change_requests:
            print(f"  - {msg}", file=sys.stderr)
        print(
            "\nTo modify a frozen test intent, create a change request at:", file=sys.stderr
        )
        print(
            "  docs/testing/change-requests/<task_id>-<timestamp>.md", file=sys.stderr
        )
        return 1

    print(
        "[check_implementer_did_not_modify_frozen_test_intent] OK: "
        "all test intent modifications have change requests."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
