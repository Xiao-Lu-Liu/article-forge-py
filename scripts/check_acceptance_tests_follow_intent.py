#!/usr/bin/env python3
"""Anti-cheating lint for acceptance tests.

Gate 2: Checks that acceptance tests follow their test intent and do not:
- Call private methods (._xxx)
- Directly mutate protected state fields (wf.stage, wf.round, wf.status)
- Bypass the public_entrypoint defined in the intent
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

from app.validation.contracts import REPO_ROOT
from app.validation.freeze import acceptance_test_files, changed_acceptance_tests
from app.validation.test_intent import (
    TestCaseIntent,
    find_intent_for_test_name,
)


# Patterns for detecting anti-patterns
PRIVATE_METHOD_RE = re.compile(r"\._[a-zA-Z_][a-zA-Z0-9_]*\(")
STATE_MUTATION_RE = re.compile(
    r"(?:wf|workflow|run|self\.workflow|self\.run)\.(stage|round|status)\s*="
)


class ViolationCollector(ast.NodeVisitor):
    """AST visitor that collects anti-cheating violations."""

    def __init__(self, filepath: str, is_skeleton: bool = False):
        self.filepath = filepath
        self.violations: list[str] = []
        self.current_function: str | None = None
        self.calls_made: set[str] = set()
        self.raw_calls: list[tuple[str | None, str]] = []
        self.is_skeleton = is_skeleton

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        old_func = self.current_function
        self.current_function = node.name
        self.generic_visit(node)
        self.current_function = old_func

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        old_func = self.current_function
        self.current_function = node.name
        self.generic_visit(node)
        self.current_function = old_func

    def visit_Call(self, node: ast.Call) -> None:
        # Track all calls for public_entrypoint bypass detection
        if isinstance(node.func, ast.Attribute):
            self.calls_made.add(node.func.attr)
            owner = node.func.value.id if isinstance(node.func.value, ast.Name) else None
            self.raw_calls.append((owner, node.func.attr))
        elif isinstance(node.func, ast.Name):
            self.calls_made.add(node.func.id)
            self.raw_calls.append((None, node.func.id))

        # Check for private method calls
        if isinstance(node.func, ast.Attribute):
            if node.func.attr.startswith("_") and not node.func.attr.startswith("__"):
                self.violations.append(
                    f"{self._location(node)}: private method call: .{node.func.attr}()"
                )
        elif isinstance(node.func, ast.Name) and node.func.id.startswith("_"):
            self.violations.append(
                f"{self._location(node)}: private function call: {node.func.id}()"
            )
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Attribute):
                attr_name = target.attr
                if attr_name in ("stage", "round", "status"):
                    # Check if it's on a workflow/run object
                    if isinstance(target.value, ast.Name):
                        name = target.value.id
                        if name in ("wf", "workflow", "run", "self"):
                            self.violations.append(
                                f"{self._location(node)}: direct mutation of {name}.{attr_name}"
                            )
        self.generic_visit(node)

    def _location(self, node: ast.AST) -> str:
        lineno = node.lineno or 0
        func_part = f" in {self.current_function}" if self.current_function else ""
        return f"{self.filepath}:{lineno}{func_part}"


def is_test_skeleton(tree: ast.AST) -> bool:
    """Return True if the test is a skeleton (only has pytest.skip or pass)."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            # Check if function body is only pytest.skip() or pass
            body = list(node.body)
            # Skip initial docstring
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                body = body[1:]
            if len(body) == 1:
                stmt = body[0]
                # pytest.skip("...")
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                    if isinstance(stmt.value.func, ast.Attribute):
                        if stmt.value.func.attr == "skip" and isinstance(stmt.value.func.value, ast.Name) and stmt.value.func.value.id == "pytest":
                            return True
                    elif isinstance(stmt.value.func, ast.Name) and stmt.value.func.id == "skip":
                        return True
                # pass
                if isinstance(stmt, ast.Pass):
                    return True
    return False


def check_file_violations(path: Path, intent: TestIntent | None) -> list[str]:
    """Return list of violations found in one acceptance test file.

    If intent is provided, also checks for public_entrypoint bypass.
    Skeleton tests (with pytest.skip) are exempt from public_entrypoint check.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as e:
        return [f"{path}: syntax error: {e}"]

    skeleton = is_test_skeleton(tree)
    visitor = ViolationCollector(str(path), is_skeleton=skeleton)
    visitor.visit(tree)
    violations = visitor.violations

    # Check public_entrypoint bypass only for non-skeleton tests
    if intent and not skeleton:
        # Get test function names defined in this file
        test_names_in_file = {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
        }
        # Only check test_cases whose test_name matches a test in this file
        for test_case in intent.tests:
            if test_case.test_name not in test_names_in_file:
                continue
            public_method = test_case.public_entrypoint.split(".")[-1]
            if public_method and public_method not in visitor.calls_made:
                violations.append(
                    f"{path}: test {test_case.test_name} does not call public_entrypoint "
                    f"{test_case.public_entrypoint} (expected call to {public_method})"
                )
            violations.extend(check_must_not_do_rules(path, test_case, visitor))

    return violations


def check_must_not_do_rules(
    path: Path,
    test_case: TestCaseIntent,
    visitor: ViolationCollector,
) -> list[str]:
    """Return violations derived from the intent's ``must_not_do`` rules."""
    text = path.read_text(encoding="utf-8")
    violations: list[str] = []

    for rule in test_case.must_not_do:
        normalized = rule.strip().lower()

        if normalized == "manually mutate workflow stage":
            if re.search(r"(?:wf|workflow|run)\.stage\s*=", text):
                violations.append(
                    f"{path}: violates must_not_do '{rule}'"
                )
        elif normalized == "manually mutate round":
            if re.search(r"(?:wf|workflow|run)\.round\s*=", text):
                violations.append(
                    f"{path}: violates must_not_do '{rule}'"
                )
        elif normalized == "manually mutate status":
            if re.search(r"(?:wf|workflow|run)\.status\s*=", text):
                violations.append(
                    f"{path}: violates must_not_do '{rule}'"
                )
        elif normalized == "call private methods":
            if any(call_name.startswith("_") for _, call_name in visitor.raw_calls):
                violations.append(
                    f"{path}: violates must_not_do '{rule}'"
                )
        elif normalized == "bypass public_entrypoint":
            public_method = test_case.public_entrypoint.split(".")[-1]
            if public_method not in visitor.calls_made:
                violations.append(
                    f"{path}: violates must_not_do '{rule}'"
                )
        elif normalized == "skip checkpoint resolution path":
            if "resolve_checkpoint(" not in text:
                violations.append(
                    f"{path}: violates must_not_do '{rule}' (no checkpoint resolution call found)"
                )

    return violations


def check_missing_intent(path: Path) -> str | None:
    """Check if the acceptance test has a corresponding test intent.

    Returns an error message if no intent is found, None otherwise.
    """
    # Extract test function names from the file
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return None

    test_names = [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    ]

    for test_name in test_names:
        intent = find_intent_for_test_name(test_name)
        if intent is None:
            return f"{path}: test {test_name} has no corresponding test intent in docs/testing/"

    return None


def get_intent_for_path(path: Path):
    """Get the test intent that corresponds to this acceptance test file."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return None

    test_names = [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    ]

    for test_name in test_names:
        intent = find_intent_for_test_name(test_name)
        if intent:
            return intent
    return None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check acceptance tests for anti-cheating violations."
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero on any warning.",
    )
    parser.add_argument(
        "--changed-only",
        action="store_true",
        help="Only check files that are currently changed.",
    )
    args = parser.parse_args()

    if args.changed_only:
        changed = changed_acceptance_tests()
        paths = [REPO_ROOT / f for f in changed]
        paths = [p for p in paths if p.exists() and p.suffix == ".py"]
    else:
        paths = acceptance_test_files()

    if not paths:
        print("[check_acceptance_tests_follow_intent] No acceptance test files found.")
        return 0

    all_violations: dict[Path, list[str]] = {}
    missing_intents: list[str] = []

    for path in paths:
        intent = get_intent_for_path(path)
        violations = check_file_violations(path, intent)
        if violations:
            all_violations[path] = violations

        missing = check_missing_intent(path)
        if missing:
            missing_intents.append(missing)

    if all_violations:
        print(
            "[check_acceptance_tests_follow_intent] Anti-cheating violations found:",
            file=sys.stderr,
        )
        for path, violations in all_violations.items():
            for v in violations:
                print(f"  - {v}", file=sys.stderr)

    if missing_intents:
        print(
            "[check_acceptance_tests_follow_intent] Tests without corresponding intent:",
            file=sys.stderr,
        )
        for msg in missing_intents:
            print(f"  - {msg}", file=sys.stderr)

    if all_violations:
        return 1

    if missing_intents and args.strict:
        return 1

    print(
        f"[check_acceptance_tests_follow_intent] OK: {len(paths)} acceptance test(s) checked."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
