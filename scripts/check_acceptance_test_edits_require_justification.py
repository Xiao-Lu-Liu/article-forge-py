#!/usr/bin/env python3
"""Check that acceptance test edits include justification frontmatter.

Gate 4: Ensures that when acceptance tests are modified, they include
a # justification: block explaining why the change was made.
"""

from __future__ import annotations

import argparse
import sys

from app.validation.contracts import REPO_ROOT
from app.validation.freeze import (
    changed_acceptance_tests,
    has_valid_justification,
    parse_justification_block,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check that acceptance test edits include justification."
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero on any warning.",
    )
    args = parser.parse_args()

    changed = changed_acceptance_tests()

    if not changed:
        print(
            "[check_acceptance_test_edits_require_justification] "
            "No acceptance tests changed; nothing to check."
        )
        return 0

    paths = [REPO_ROOT / f for f in changed]
    paths = [p for p in paths if p.exists() and p.suffix == ".py"]

    missing_justification: list[str] = []
    invalid_justification: list[str] = []

    for path in paths:
        if not has_valid_justification(path):
            missing_justification.append(str(path))
        else:
            # Check that justification has all required fields
            parsed = parse_justification_block(path)
            if parsed:
                missing_fields = []
                if "reason" not in parsed:
                    missing_fields.append("reason")
                if "design_id" not in parsed:
                    missing_fields.append("design_id")
                if "is_design_change" not in parsed:
                    missing_fields.append("is_design_change")

                if missing_fields:
                    invalid_justification.append(
                        f"{path}: justification block missing fields: {missing_fields}"
                    )

    if missing_justification:
        print(
            "[check_acceptance_test_edits_require_justification] "
            "Acceptance tests modified without justification:",
            file=sys.stderr,
        )
        for path in missing_justification:
            print(f"  - {path}", file=sys.stderr)
        print(
            "\nAdd a justification block at the top of the file:", file=sys.stderr
        )
        print(
            "  # justification:", file=sys.stderr
        )
        print(
            "  #   reason: \"...\"", file=sys.stderr
        )
        print(
            "  #   design_id: \"M3-T002\"", file=sys.stderr
        )
        print(
            "  #   is_design_change: false", file=sys.stderr
        )

    if invalid_justification:
        print(
            "[check_acceptance_test_edits_require_justification] "
            "Invalid justification blocks:",
            file=sys.stderr,
        )
        for msg in invalid_justification:
            print(f"  - {msg}", file=sys.stderr)

    if missing_justification:
        return 1

    if invalid_justification and args.strict:
        return 1

    print(
        f"[check_acceptance_test_edits_require_justification] OK: "
        f"{len(paths)} acceptance test(s) have valid justification."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
