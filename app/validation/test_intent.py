"""Test intent parsing and validation for the blind case writer scheme.

This module provides the machine-readable layer for test intent files stored
in docs/testing/*.yaml. Test intents define what should be tested without
revealing how the implementation works.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.validation.contracts import (
    DOCS_DIR,
    MILESTONE_TO_DESIGN_DOC,
    REPO_ROOT,
    DesignContract,
    TestContract,
)
from app.validation.parsers import parse_test_contracts


TESTING_DIR = DOCS_DIR / "testing"
CHANGE_REQUESTS_DIR = TESTING_DIR / "change-requests"
ACCEPTANCE_TESTS_DIR = REPO_ROOT / "tests" / "acceptance"

TEST_ID_RE = re.compile(r"^([A-Z0-9]+)-T(\d+)$")


@dataclass(frozen=True)
class ObservableAssertion:
    """One observable behavior that must be verified by the acceptance test."""

    assertion: str


@dataclass(frozen=True)
class TestCaseIntent:
    """Intent for one test case within a test intent file."""

    test_id: str
    test_name: str
    purpose: str
    public_entrypoint: str
    scope_files: tuple[str, ...]
    must_not_do: tuple[str, ...]
    observable_assertions: tuple[ObservableAssertion, ...]


@dataclass(frozen=True)
class TestIntent:
    """A test intent file containing one or more test case intents."""

    task_id: str
    milestone: str
    tests: tuple[TestCaseIntent, ...]
    path: Path = field(hash=False)

    @property
    def task_id_clean(self) -> str:
        """Return task_id without any prefix/suffix whitespace."""
        return self.task_id.strip()


REQUIRED_TOP_LEVEL_FIELDS = ("task_id", "milestone", "tests")
REQUIRED_TEST_FIELDS = (
    "test_id",
    "test_name",
    "purpose",
    "public_entrypoint",
    "scope_files",
    "must_not_do",
    "observable_assertions",
)


def _parse_test_case(data: dict[str, Any]) -> TestCaseIntent:
    """Parse one test entry from a test intent YAML dict."""
    must_not_do = tuple(data.get("must_not_do", []))
    observable_assertions = tuple(
        ObservableAssertion(assertion=a)
        for a in data.get("observable_assertions", [])
    )
    return TestCaseIntent(
        test_id=data["test_id"],
        test_name=data["test_name"],
        purpose=data.get("purpose", ""),
        public_entrypoint=data.get("public_entrypoint", ""),
        scope_files=tuple(data.get("scope_files", [])),
        must_not_do=must_not_do,
        observable_assertions=observable_assertions,
    )


def parse_test_intent(path: Path) -> tuple[TestIntent, list[str]]:
    """Parse one test intent YAML file.

    Returns (TestIntent, errors). Errors are schema violations.
    """
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        return TestIntent(task_id="", milestone="", tests=(), path=path), [f"invalid YAML: {e}"]

    if not isinstance(data, dict):
        return TestIntent(task_id="", milestone="", tests=(), path=path), ["YAML must be a dict"]

    errors: list[str] = []

    # Check required top-level fields
    for field_name in REQUIRED_TOP_LEVEL_FIELDS:
        if field_name not in data:
            errors.append(f"missing top-level field: {field_name}")

    if errors:
        return TestIntent(task_id="", milestone="", tests=(), path=path), errors

    # Validate tests is a list
    if not isinstance(data.get("tests"), list):
        return TestIntent(task_id="", milestone="", tests=(), path=path), ["tests must be a list"]

    # Parse each test case
    parsed_tests: list[TestCaseIntent] = []
    for i, test_data in enumerate(data["tests"]):
        if not isinstance(test_data, dict):
            errors.append(f"tests[{i}] must be a dict")
            continue

        test_errors: list[str] = []

        # Check required test fields
        for field_name in REQUIRED_TEST_FIELDS:
            if field_name not in test_data:
                test_errors.append(f"tests[{i}] missing field: {field_name}")

        # Validate test_id format
        test_id = test_data.get("test_id", "")
        if test_id and not TEST_ID_RE.match(test_id):
            test_errors.append(f"tests[{i}] invalid test_id format: {test_id}")

        if test_errors:
            errors.extend(test_errors)
            continue

        try:
            parsed_tests.append(_parse_test_case(test_data))
        except Exception as e:
            errors.append(f"tests[{i}] parse error: {e}")

    if not parsed_tests and not errors:
        errors.append("tests list cannot be empty")

    intent = TestIntent(
        task_id=data.get("task_id", ""),
        milestone=data.get("milestone", ""),
        tests=tuple(parsed_tests),
        path=path,
    )
    return intent, errors


def parse_test_intents_dir() -> tuple[list[TestIntent], dict[Path, list[str]]]:
    """Scan docs/testing/ for all test intent YAML files.

    Returns (intents, all_errors) where all_errors maps problem files to their errors.
    """
    if not TESTING_DIR.exists():
        return [], {}

    intents: list[TestIntent] = []
    all_errors: dict[Path, list[str]] = {}

    for path in sorted(TESTING_DIR.glob("*.yaml")):
        intent, errors = parse_test_intent(path)
        if errors:
            all_errors[path] = errors
        else:
            intents.append(intent)

    return intents, all_errors


def validate_test_intent_against_design_doc(intent: TestIntent) -> list[str]:
    """Check that test_id/test_name in the intent align with the design doc.

    Uses existing parse_test_contracts() to extract contracts from the milestone
    design doc, then cross-references.
    """
    errors: list[str] = []

    design_path = MILESTONE_TO_DESIGN_DOC.get(intent.milestone.upper())
    if not design_path:
        errors.append(f"no design doc found for milestone: {intent.milestone}")
        return errors

    if not design_path.exists():
        errors.append(f"design doc missing: {design_path}")
        return errors

    design_text = design_path.read_text(encoding="utf-8")
    design_contracts: dict[str, TestContract] = {
        tc.test_id: tc for tc in parse_test_contracts(design_text)
    }

    for test_case in intent.tests:
        contract = design_contracts.get(test_case.test_id)
        if not contract:
            errors.append(
                f"{test_case.test_id}: test_id not found in design doc {design_path.name}"
            )
            continue

        if contract.test_name != test_case.test_name:
            errors.append(
                f"{test_case.test_id}: test_name mismatch. "
                f"intent={test_case.test_name}, design={contract.test_name}"
            )

    return errors


def discover_test_intents() -> dict[str, TestIntent]:
    """Return all test intents indexed by their task_id.

    This is useful for Gate 2 (anti-cheating) to look up the intent
    that corresponds to a given acceptance test.
    """
    intents, _ = parse_test_intents_dir()
    return {intent.task_id: intent for intent in intents}


def find_intent_for_test_name(test_name: str) -> TestIntent | None:
    """Find the test intent that contains a test case matching test_name.

    Returns None if no matching intent is found.
    """
    intents, _ = parse_test_intents_dir()
    for intent in intents:
        for test_case in intent.tests:
            if test_case.test_name == test_name:
                return intent
    return None
