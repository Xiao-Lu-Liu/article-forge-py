#!/usr/bin/env python3
"""Validate test intent YAML files against the schema.

Gate 1: Checks that docs/testing/*.yaml files are valid YAML with required fields,
and that test_id/test_name align with the milestone design doc contracts.
"""

from __future__ import annotations

import argparse
import sys

from app.validation.test_intent import (
    TESTING_DIR,
    parse_test_intent,
    parse_test_intents_dir,
    validate_test_intent_against_design_doc,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate test intent YAML files in docs/testing/"
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="Optional explicit test intent paths. Defaults to docs/testing/*.yaml",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero on any validation warning.",
    )
    args = parser.parse_args()

    # Collect paths to check
    if args.paths:
        from pathlib import Path
        paths = [Path(p).resolve() for p in args.paths]
    else:
        if not TESTING_DIR.exists():
            print("[check_test_intent_schema] No docs/testing/ directory found; nothing to check.")
            return 0
        paths = sorted(TESTING_DIR.glob("*.yaml"))

    if not paths:
        print("[check_test_intent_schema] No test intent files found; nothing to check.")
        return 0

    all_warnings: list[str] = []
    all_errors: list[str] = []

    for path in paths:
        intent, schema_errors = parse_test_intent(path)
        if schema_errors:
            all_errors.extend(f"{path}: {e}" for e in schema_errors)
            continue

        # Cross-reference with design doc contracts
        design_errors = validate_test_intent_against_design_doc(intent)
        if design_errors:
            all_warnings.extend(f"{path}: {e}" for e in design_errors)

    if all_errors:
        print("[check_test_intent_schema] Schema errors:", file=sys.stderr)
        for err in all_errors:
            print(f"  - {err}", file=sys.stderr)

    if all_warnings:
        print("[check_test_intent_schema] Warnings (design doc alignment):", file=sys.stderr)
        for warn in all_warnings:
            print(f"  - {warn}", file=sys.stderr)

    if all_errors:
        return 1

    if all_warnings and args.strict:
        return 1

    print(f"[check_test_intent_schema] OK: {len(paths)} test intent file(s) validated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
