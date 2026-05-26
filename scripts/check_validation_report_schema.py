#!/usr/bin/env python3
"""Validate structured validation reports against shared report contracts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.validation.contracts import REPORTS_DIR, VALIDATION_DIR
from app.validation.parsers import parse_report_frontmatter, validate_report_frontmatter


TEMPLATE_PATH = VALIDATION_DIR / "report-template.md"


def collect_report_paths(explicit_paths: list[str]) -> list[Path]:
    """Return report files to validate."""
    if explicit_paths:
        return [Path(path).resolve() for path in explicit_paths]
    if not REPORTS_DIR.exists():
        return []
    return sorted(REPORTS_DIR.glob("*.md"))


def validate_report(path: Path) -> list[str]:
    """Return schema violations for one report file."""
    report = parse_report_frontmatter(path.read_text(encoding="utf-8"))
    if not report:
        return ["missing or invalid YAML frontmatter"]
    return validate_report_frontmatter(report)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check validation reports for required structured fields."
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="Optional explicit report paths. Defaults to docs/validation/reports/*.md",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero when schema warnings are found.",
    )
    args = parser.parse_args()

    if not TEMPLATE_PATH.exists():
        print(
            f"[check_validation_report_schema] Missing template at {TEMPLATE_PATH}",
            file=sys.stderr,
        )
        return 1

    report_paths = collect_report_paths(args.paths)
    if not report_paths:
        print(
            "[check_validation_report_schema] No validation reports found; "
            "template exists and no reports were checked."
        )
        return 0

    warnings: list[str] = []
    for path in report_paths:
        if not path.exists():
            warnings.append(f"{path}: file does not exist")
            continue
        violations = validate_report(path)
        if violations:
            warnings.append(f"{path}: {violations}")

    if warnings:
        print("[check_validation_report_schema] Validation report warnings:", file=sys.stderr)
        for warning in warnings:
            print(f"  - {warning}", file=sys.stderr)
        if args.strict:
            return 1
        return 0

    print("[check_validation_report_schema] OK: all checked reports match the schema.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
