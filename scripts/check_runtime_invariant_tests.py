#!/usr/bin/env python3
"""Ensure Runtime Invariants in CLAUDE.md point to real tests.

This script parses the `## 11. Runtime Invariants` markdown table and verifies
that every referenced test name exists somewhere under `tests/`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
CLAUDE_MD = REPO_ROOT / "CLAUDE.md"
TESTS_DIR = REPO_ROOT / "tests"

TEST_NAME_RE = re.compile(r"`(test_[A-Za-z0-9_]+)`")
SECTION_HEADER = "## 11. Runtime Invariants"


def extract_invariant_test_names(path: Path) -> list[str]:
    """Return all test names listed in the Runtime Invariants table."""
    if not path.exists():
        raise FileNotFoundError(f"Missing CLAUDE.md at {path}")

    lines = path.read_text(encoding="utf-8").splitlines()

    in_section = False
    test_names: list[str] = []
    for line in lines:
        if line.startswith(SECTION_HEADER):
            in_section = True
            continue

        if in_section and line.startswith("## "):
            break

        if not in_section:
            continue

        if not line.startswith("|"):
            continue
        if line.startswith("|---"):
            continue

        matches = TEST_NAME_RE.findall(line)
        test_names.extend(matches)

    return test_names


def discover_test_definitions(tests_dir: Path) -> set[str]:
    """Return every `def test_*` name defined under tests/."""
    discovered: set[str] = set()
    for path in tests_dir.rglob("test_*.py"):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"^\s*def\s+(test_[A-Za-z0-9_]+)\s*\(", text, re.MULTILINE):
            discovered.add(match.group(1))
    return discovered


def main() -> int:
    try:
        invariant_tests = extract_invariant_test_names(CLAUDE_MD)
    except FileNotFoundError as exc:
        print(f"[check_runtime_invariant_tests] {exc}", file=sys.stderr)
        return 1

    if not invariant_tests:
        print(
            "[check_runtime_invariant_tests] No invariant tests found in CLAUDE.md.",
            file=sys.stderr,
        )
        return 1

    discovered = discover_test_definitions(TESTS_DIR)
    missing = [name for name in invariant_tests if name not in discovered]

    if missing:
        print("[check_runtime_invariant_tests] Missing invariant tests:", file=sys.stderr)
        for name in missing:
            print(f"  - {name}", file=sys.stderr)
        return 1

    print(
        "[check_runtime_invariant_tests] OK: all invariant tests referenced in "
        "CLAUDE.md exist under tests/."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
