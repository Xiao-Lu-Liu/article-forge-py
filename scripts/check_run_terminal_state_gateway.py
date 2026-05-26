#!/usr/bin/env python3
"""Guard terminal Run status persistence behind RunLifecycle.

This script scans `app/runtime/` and fails if any file other than
`run_lifecycle.py` sets `run.status` to `RunStatus.COMPLETED` or
`RunStatus.FAILED` and also persists that run via `save_run(...)`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_DIR = REPO_ROOT / "app" / "runtime"
ALLOWED_FILE = RUNTIME_DIR / "run_lifecycle.py"

TERMINAL_ASSIGNMENT_RE = re.compile(
    r"run\.status\s*=\s*RunStatus\.(COMPLETED|FAILED)"
)
SAVE_RUN_RE = re.compile(r"\bsave_run\s*\(")


def iter_runtime_files() -> list[Path]:
    """Return every runtime Python file except the allowed lifecycle gateway."""
    files: list[Path] = []
    for path in sorted(RUNTIME_DIR.rglob("*.py")):
        if path == ALLOWED_FILE:
            continue
        files.append(path)
    return files


def _indent_level(line: str) -> int:
    """Return the number of leading spaces (tabs counted as 4)."""
    stripped = line.lstrip(" ")
    spaces = len(line) - len(stripped)
    tabs = stripped.count("\t")
    return spaces + tabs * 4


def find_violations(path: Path) -> list[tuple[int, str]]:
    """Return violating line numbers and the terminal state for a file.

    A violation occurs when a terminal status assignment and a save_run call
    appear inside the same block scope (same or deeper indentation). This
    prevents both false negatives (save_run beyond a fixed line window) and
    false positives (save_run in a sibling or outer function).
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    violations: list[tuple[int, str]] = []

    for index, line in enumerate(lines):
        match = TERMINAL_ASSIGNMENT_RE.search(line)
        if not match:
            continue

        terminal_state = match.group(1)
        base_indent = _indent_level(line)

        # Scan forward within the same block scope.
        for candidate in lines[index + 1 :]:
            cand_indent = _indent_level(candidate)
            stripped = candidate.strip()

            # Stop when we exit the current block (less indented, non-empty).
            if stripped and cand_indent <= base_indent:
                break

            if SAVE_RUN_RE.search(candidate):
                violations.append((index + 1, terminal_state))
                break

    return violations


def main() -> int:
    violations: list[tuple[Path, int, str]] = []

    for path in iter_runtime_files():
        for line_number, terminal_state in find_violations(path):
            violations.append((path, line_number, terminal_state))

    if violations:
        print(
            "[check_run_terminal_state_gateway] Terminal run state must be "
            "persisted only through app/runtime/run_lifecycle.py.",
            file=sys.stderr,
        )
        for path, line_number, terminal_state in violations:
            rel = path.relative_to(REPO_ROOT)
            print(
                f"  - {rel}:{line_number} assigns RunStatus.{terminal_state} "
                "before/near save_run(...)",
                file=sys.stderr,
            )
        return 1

    print(
        "[check_run_terminal_state_gateway] OK: terminal run state persistence "
        "is routed through run_lifecycle.py."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
