#!/usr/bin/env python3
"""Validate milestone design->implementation mappings against shared contracts."""

from __future__ import annotations

import sys
from pathlib import Path

from app.validation.contracts import MILESTONE_TO_DESIGN_DOC, REPO_ROOT, VALIDATION_DIR
from app.validation.parsers import (
    discover_test_definitions,
    milestone_from_impl_map,
    parse_design_contracts,
    parse_impl_code_refs,
    parse_impl_test_refs,
    parse_py_names,
    parse_test_contracts,
)


def find_mapping_files() -> list[Path]:
    """Return all m*-impl-map.md files under docs/validation/."""
    if not VALIDATION_DIR.exists():
        return []
    return sorted(VALIDATION_DIR.glob("m*-impl-map.md"))


def validate_symbol(path: Path, ref: str) -> list[str]:
    """Return symbol-level validation errors for one ``path::ref`` reference."""
    errors: list[str] = []
    filepath = REPO_ROOT / path
    if not filepath.exists():
        errors.append(f"  Missing file: {path}")
        return errors

    if path.suffix != ".py":
        return errors

    try:
        names = parse_py_names(filepath)
    except SyntaxError as exc:
        errors.append(f"  Syntax error in {path}: {exc}")
        return errors

    parts = ref.split(".")
    if len(parts) == 1:
        if parts[0] not in names:
            available = ", ".join(sorted(names.keys())) or "(none)"
            errors.append(f"  {path}::{ref} not found (top-level names: {available})")
    elif len(parts) == 2:
        cls, member = parts
        if cls not in names:
            available = ", ".join(sorted(names.keys())) or "(none)"
            errors.append(f"  {path}::{cls} not found (top-level names: {available})")
        elif member not in names[cls]:
            available = ", ".join(sorted(names[cls])) or "(none)"
            errors.append(f"  {path}::{ref} not found (members of {cls}: {available})")
    else:
        errors.append(f"  {path}::{ref} has too many dots")

    return errors


def check_mapping_file(path: Path, discovered_tests: set[str]) -> list[str]:
    """Return validation errors for one impl-map file."""
    text = path.read_text(encoding="utf-8")
    milestone = milestone_from_impl_map(path)
    design_doc = MILESTONE_TO_DESIGN_DOC[milestone]
    design_text = design_doc.read_text(encoding="utf-8")

    design_contracts = parse_design_contracts(design_text)
    test_contracts = parse_test_contracts(design_text)
    code_refs = parse_impl_code_refs(text)
    test_refs = parse_impl_test_refs(text)

    errors: list[str] = []
    design_ids = {item.contract_id for item in design_contracts}
    mapped_design_ids = {item.contract_id for item in code_refs}
    missing_design_ids = sorted(design_ids - mapped_design_ids)
    unknown_design_ids = sorted(mapped_design_ids - design_ids)

    if missing_design_ids:
        errors.append(f"[{path.name}] Missing design mappings for ids: {missing_design_ids}")
    if unknown_design_ids:
        errors.append(f"[{path.name}] Unknown design ids: {unknown_design_ids}")

    test_ids = {item.test_id for item in test_contracts}
    mapped_test_ids = {item.test_id for item in test_refs}
    missing_test_ids = sorted(test_ids - mapped_test_ids)
    unknown_test_ids = sorted(mapped_test_ids - test_ids)
    if missing_test_ids:
        errors.append(f"[{path.name}] Missing test mappings for ids: {missing_test_ids}")
    if unknown_test_ids:
        errors.append(f"[{path.name}] Unknown test ids: {unknown_test_ids}")

    design_test_names = {item.test_id: item.test_name for item in test_contracts}
    for item in test_refs:
        expected_name = design_test_names.get(item.test_id)
        if expected_name and expected_name != item.test_name:
            errors.append(
                f"[{path.name}] Test id {item.test_id} points to {item.test_name}, "
                f"expected {expected_name}"
            )
        if item.test_name not in discovered_tests:
            errors.append(f"[{path.name}] Test not found: {item.test_name}")

    for item in code_refs:
        ref_errors = validate_symbol(Path(item.file_ref), item.symbol_ref)
        if ref_errors:
            errors.append(
                f"[{path.name}] Invalid reference for {item.contract_id}: "
                f"`{item.file_ref}::{item.symbol_ref}`"
            )
            errors.extend(ref_errors)

    return errors


def main() -> int:
    mapping_files = find_mapping_files()
    if not mapping_files:
        print("[check_impl_map] No mapping files found in docs/validation/.")
        return 0

    discovered_tests = discover_test_definitions(REPO_ROOT / "tests")
    all_errors: list[str] = []
    for path in mapping_files:
        all_errors.extend(check_mapping_file(path, discovered_tests))

    if all_errors:
        print("[check_impl_map] FAIL", file=sys.stderr)
        for err in all_errors:
            print(err, file=sys.stderr)
        return 1

    total_refs = sum(len(parse_impl_code_refs(path.read_text(encoding="utf-8"))) for path in mapping_files)
    total_tests = sum(len(parse_impl_test_refs(path.read_text(encoding="utf-8"))) for path in mapping_files)
    print(
        f"[check_impl_map] OK: {len(mapping_files)} file(s), "
        f"{total_refs} code reference(s), {total_tests} test reference(s) validated."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
