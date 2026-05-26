"""Parsers for design docs, impl maps, and validation reports."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import yaml

from app.validation.contracts import (
    ImplCodeRef,
    ImplTestRef,
    REPORT_VERDICTS,
    REQUIRED_REPORT_FIELDS,
    DesignContract,
    TestContract,
)


DESIGN_ID_RE = re.compile(r"\[design_id:\s*([A-Z0-9-]+)\]")
TEST_ID_RE = re.compile(r"\[test_id:\s*([A-Z0-9-]+)\]")
BACKTICK_NAME_RE = re.compile(r"`([^`]+)`")
IMPL_CODE_RE = re.compile(r"- \[[ xX]\]\s*([A-Z0-9-]+)\s*->\s*`([^`]+\.py)::([^`]+)`")
IMPL_TEST_RE = re.compile(r"- \[[ xX]\]\s*([A-Z0-9-]+)\s*->\s*`(test_[A-Za-z0-9_]+)`")
MILESTONE_RE = re.compile(r"^(m(?:[1-5]|4-5))\-impl\-map\.md$", re.IGNORECASE)


def milestone_from_impl_map(path: Path) -> str:
    """Return the milestone name (e.g. M2) from an impl-map path."""
    match = MILESTONE_RE.match(path.name)
    if not match:
        raise ValueError(f"Unsupported impl-map filename: {path.name}")
    milestone = match.group(1).upper()
    if milestone == "M4-5":
        return "M4.5"
    return milestone


def parse_design_contracts(text: str) -> list[DesignContract]:
    """Extract stable design contracts from a milestone design doc."""
    contracts: list[DesignContract] = []
    for line in text.splitlines():
        match = DESIGN_ID_RE.search(line)
        if not match:
            continue
        contract_id = match.group(1)
        cleaned = DESIGN_ID_RE.sub("", line).strip(" -")
        contracts.append(DesignContract(contract_id=contract_id, text=cleaned))
    return contracts


def parse_test_contracts(text: str) -> list[TestContract]:
    """Extract pinned behavior tests from a milestone design doc."""
    tests: list[TestContract] = []
    for line in text.splitlines():
        match = TEST_ID_RE.search(line)
        if not match:
            continue
        test_id = match.group(1)
        names = BACKTICK_NAME_RE.findall(line)
        test_name = next((name for name in names if name.startswith("test_")), "")
        cleaned = TEST_ID_RE.sub("", line).strip(" -")
        tests.append(TestContract(test_id=test_id, test_name=test_name, text=cleaned))
    return tests


def parse_impl_code_refs(text: str) -> list[ImplCodeRef]:
    """Extract ``design_id -> path::symbol`` references from impl-map markdown."""
    return [
        ImplCodeRef(contract_id=match.group(1), file_ref=match.group(2), symbol_ref=match.group(3))
        for match in IMPL_CODE_RE.finditer(text)
    ]


def parse_impl_test_refs(text: str) -> list[ImplTestRef]:
    """Extract ``test_id -> test_name`` references from impl-map markdown."""
    return [
        ImplTestRef(test_id=match.group(1), test_name=match.group(2))
        for match in IMPL_TEST_RE.finditer(text)
    ]


def discover_test_definitions(tests_dir: Path) -> set[str]:
    """Return every ``def test_*`` name defined under tests/."""
    discovered: set[str] = set()
    for path in tests_dir.rglob("test_*.py"):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"^\s*def\s+(test_[A-Za-z0-9_]+)\s*\(", text, re.MULTILINE):
            discovered.add(match.group(1))
    return discovered


def parse_py_names(path: Path) -> dict[str, set[str]]:
    """Return top-level Python names and class members for reference validation."""
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    names: dict[str, set[str]] = {}
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.ClassDef):
            members: set[str] = set()
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    members.add(child.name)
                elif isinstance(child, ast.Assign):
                    for target in child.targets:
                        if isinstance(target, ast.Name):
                            members.add(target.id)
                elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                    members.add(child.target.id)
            names[node.name] = members
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names[node.name] = set()
    return names


def parse_report_frontmatter(text: str) -> dict[str, Any]:
    """Parse YAML frontmatter from a markdown validation report."""
    if not text.startswith("---\n"):
        return {}
    parts = text.split("\n---\n", 1)
    if len(parts) != 2:
        return {}
    try:
        parsed = yaml.safe_load(parts[0][4:]) or {}
    except yaml.YAMLError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def validate_report_frontmatter(report: dict[str, Any]) -> list[str]:
    """Return report schema violations for parsed frontmatter."""
    errors: list[str] = []
    missing = [field for field in REQUIRED_REPORT_FIELDS if field not in report]
    if missing:
        errors.append(f"missing fields: {missing}")

    verdict = report.get("verdict")
    if verdict is not None and verdict not in REPORT_VERDICTS:
        errors.append(f"invalid verdict: {verdict}")

    for field in REQUIRED_REPORT_FIELDS[2:]:
        if field in report and not isinstance(report[field], list):
            errors.append(f"{field} must be a list")

    if verdict == "pass" and report.get("blockers"):
        errors.append("pass reports must not contain blockers")
    if verdict == "fail" and not report.get("blockers"):
        errors.append("fail reports must include at least one blocker")

    return errors
