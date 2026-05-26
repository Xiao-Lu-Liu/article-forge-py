"""Shared article artifact path rules.

Single source of truth for workflow artifact naming and relative paths.
"""

from __future__ import annotations

from pathlib import Path
from pathlib import PurePosixPath


ARTIFACT_PATTERNS: dict[str, str] = {
    "intent": "articles/{slug}/intent.md",
    "series_context": "articles/{slug}/series-context.md",
    "research": "articles/{slug}/research.md",
    "brief": "articles/{slug}/brief.md",
    "plan": "articles/{slug}/plan-v{round}.md",
    "contract": "articles/{slug}/contract-v{round}.json",
    "fix_contract": "articles/{slug}/fix-contract-v{round}.json",
    "plan_validation": "articles/{slug}/plan-validation-v{round}.md",
    "draft": "articles/{slug}/draft-v{round}.md",
    "review": "articles/{slug}/review-v{round}.md",
    "fact_check": "articles/{slug}/fact-check-v{round}.md",
    "final": "articles/{slug}/final.md",
}

STABLE_ARTIFACTS: set[str] = {"intent", "series_context", "research", "brief", "final"}
VERSIONED_ARTIFACTS: set[str] = {
    "plan",
    "contract",
    "fix_contract",
    "plan_validation",
    "draft",
    "review",
    "fact_check",
}


def artifact_relative_path(slug: str, artifact_type: str, round: int | None = None) -> str:
    """Return a workspace-relative artifact path such as articles/{slug}/intent.md."""
    pattern = ARTIFACT_PATTERNS.get(artifact_type)
    if pattern is None:
        raise ValueError(f"Unknown artifact type: {artifact_type}")
    if artifact_type in VERSIONED_ARTIFACTS:
        if round is None:
            raise ValueError(f"Artifact type '{artifact_type}' requires a round number.")
        return pattern.format(slug=slug, round=round)
    return pattern.format(slug=slug)


def artifact_file_name(artifact_type: str, round: int | None = None) -> str:
    """Return the canonical artifact file name without the article directory."""
    return PurePosixPath(
        artifact_relative_path("_", artifact_type, round)
    ).name


def artifact_path(base_dir: Path, slug: str, artifact_type: str, round: int | None = None) -> Path:
    """Resolve artifact absolute path under the provided base dir."""
    return base_dir / artifact_relative_path(slug, artifact_type, round)


def article_dir(base_dir: Path, slug: str) -> Path:
    """Resolve canonical article directory: articles/{slug}."""
    return base_dir / "articles" / slug
