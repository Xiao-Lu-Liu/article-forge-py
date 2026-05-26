"""Central validation contracts for milestone docs and reports.

These constants are the code-level source of truth for the repository's
validation artifacts. CLI scripts should consume this module instead of
duplicating milestone mappings or required schema fields.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
DESIGN_DIR = DOCS_DIR / "design"
VALIDATION_DIR = DOCS_DIR / "validation"
REPORTS_DIR = VALIDATION_DIR / "reports"

MILESTONE_TO_DESIGN_DOC: dict[str, Path] = {
    "M1": DESIGN_DIR / "m1-runtime-skeleton.md",
    "M2": DESIGN_DIR / "m2-tooling-approval.md",
    "M3": DESIGN_DIR / "m3-article-workflow.md",
    "M4": DESIGN_DIR / "m4-ux-surface.md",
    "M4.5": DESIGN_DIR / "m4-5-usable-article-workflow.md",
    "M5": DESIGN_DIR / "m5-intent-clarification-loop-control.md",
}

REQUIRED_REPORT_FIELDS = (
    "milestone",
    "verdict",
    "blockers",
    "unmet_acceptance_criteria",
    "spec_deviations",
    "acceptance_gaps",
    "reference_mismatches",
    "next_actions",
)

REPORT_VERDICTS = {"pass", "fail"}


@dataclass(frozen=True)
class DesignContract:
    """One machine-addressable design statement from a milestone doc."""

    contract_id: str
    text: str


@dataclass(frozen=True)
class TestContract:
    """One machine-addressable pinned behavior test from a milestone doc."""

    test_id: str
    test_name: str
    text: str


@dataclass(frozen=True)
class ImplCodeRef:
    """One impl-map reference from design id to code symbol."""

    contract_id: str
    file_ref: str
    symbol_ref: str


@dataclass(frozen=True)
class ImplTestRef:
    """One impl-map reference from test id to test function."""

    test_id: str
    test_name: str
