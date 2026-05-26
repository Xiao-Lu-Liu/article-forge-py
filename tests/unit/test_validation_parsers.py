"""Unit tests for repo validation contracts and parsers."""

from __future__ import annotations

from app.validation.contracts import MILESTONE_TO_DESIGN_DOC, VALIDATION_DIR
from app.validation.parsers import (
    milestone_from_impl_map,
    parse_design_contracts,
    parse_impl_code_refs,
    parse_impl_test_refs,
    parse_report_frontmatter,
    parse_test_contracts,
    validate_report_frontmatter,
)


def test_m2_design_doc_contracts_are_machine_addressable() -> None:
    design_text = MILESTONE_TO_DESIGN_DOC["M2"].read_text(encoding="utf-8")

    design_contracts = parse_design_contracts(design_text)
    test_contracts = parse_test_contracts(design_text)

    assert any(item.contract_id == "M2-D001" for item in design_contracts)
    assert any(item.contract_id == "M2-D023" for item in design_contracts)
    assert any(item.test_id == "M2-T001" for item in test_contracts)
    assert any(item.test_id == "M2-T011" for item in test_contracts)


def test_m2_impl_map_references_cover_known_contract_ids() -> None:
    impl_map = (VALIDATION_DIR / "m2-impl-map.md").read_text(encoding="utf-8")

    code_refs = parse_impl_code_refs(impl_map)
    test_refs = parse_impl_test_refs(impl_map)

    assert any(item.contract_id == "M2-D001" for item in code_refs)
    assert any(item.contract_id == "M2-D023" for item in code_refs)
    assert any(item.test_id == "M2-T001" for item in test_refs)
    assert any(item.test_id == "M2-T011" for item in test_refs)


def test_milestone_from_impl_map_parses_filename() -> None:
    milestone = milestone_from_impl_map(VALIDATION_DIR / "m2-impl-map.md")
    assert milestone == "M2"


def test_report_frontmatter_is_valid_in_template() -> None:
    template_text = (VALIDATION_DIR / "report-template.md").read_text(encoding="utf-8")
    report = parse_report_frontmatter(template_text)

    assert report["milestone"] == "M1"
    assert validate_report_frontmatter(report) == []


def test_fail_report_requires_blocker_but_pass_report_must_not_have_one() -> None:
    fail_report = {
        "milestone": "M2",
        "verdict": "fail",
        "blockers": [],
        "unmet_acceptance_criteria": [],
        "spec_deviations": [],
        "acceptance_gaps": [],
        "reference_mismatches": [],
        "next_actions": [],
    }
    pass_report = {
        **fail_report,
        "verdict": "pass",
        "blockers": ["should not exist"],
    }

    assert "fail reports must include at least one blocker" in validate_report_frontmatter(fail_report)
    assert "pass reports must not contain blockers" in validate_report_frontmatter(pass_report)
