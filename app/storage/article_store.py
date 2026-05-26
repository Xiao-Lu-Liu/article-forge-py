"""Article artifact storage.

Manages naming, read/write, listing, and validation of article artifacts
under ``articles/{slug}/``. Does NOT handle runtime state/event/approval
persistence; that remains the responsibility of runtime stores.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.workflows.article.artifact_paths import (
    STABLE_ARTIFACTS as _STABLE_ARTIFACTS,
    VERSIONED_ARTIFACTS as _VERSIONED_ARTIFACTS,
    article_dir as _shared_article_dir,
    artifact_path as _shared_artifact_path,
)
from app.workflows.article.models import ArtifactMetadata

# Regex for validating versioned artifact filenames.
_VERSIONED_RE = re.compile(r"^(plan|draft|review|fact-check)-v(\d+)\.md$")
_CONTRACT_RE = re.compile(r"^contract-v(\d+)\.json$")
_FIX_CONTRACT_RE = re.compile(r"^fix-contract-v(\d+)\.json$")
_PLAN_VALIDATION_RE = re.compile(r"^plan-validation-v(\d+)\.md$")
_FACT_RISK_RE = re.compile(
    r"(?:\*\*)?\s*(?:总体风险|overall risk|risk)\s*(?:\*\*)?\s*[:：]\s*(?:\*\*)?\s*(low|medium|high)\s*(?:\*\*)?",
    re.IGNORECASE,
)
_BOOL_FIELD_RE = re.compile(
    r"^\s*(suggested_rewrite|rewrite_required)\s*[:：]\s*(true|false)\s*$",
    re.IGNORECASE,
)
_RESEARCH_SOURCE_COUNT_RE = re.compile(r"搜索来源数量[:：]\**\s*(\d+)")
_MD_LINK_RE = re.compile(r"\[[^\]]+\]\((https?://[^)\s]+)\)")
_RESEARCH_STATUS_LINE_RE = re.compile(
    r"^\s*(research_status|status)\s*[:：]\s*`?\s*(sufficient|insufficient)\s*`?\s*$",
    re.IGNORECASE,
)


@dataclass
class ArticleStore:
    """Persists article artifacts to the local filesystem.

    Responsibilities:
    - Allocate ``articles/{slug}/`` directories.
    - Enforce artifact naming rules.
    - Read/write/list article files.

    Not responsible for:
    - Runtime state/event/approval/session/run persistence.
    - Workflow stage transitions.
    """

    base_dir: Path

    def _article_dir(self, slug: str) -> Path:
        return _shared_article_dir(self.base_dir, slug)

    def ensure_article_dir(self, slug: str) -> Path:
        """Create the article directory if it does not exist."""
        path = self._article_dir(slug)
        path.mkdir(parents=True, exist_ok=True)
        return path

    # ------------------------------------------------------------------
    # Naming / validation
    # ------------------------------------------------------------------

    def artifact_path(self, slug: str, artifact_type: str, round: int | None = None) -> Path:
        """Return the filesystem path for an artifact."""
        return _shared_artifact_path(self.base_dir, slug, artifact_type, round)

    def validate_artifact_name(self, file_name: str, artifact_type: str | None = None) -> bool:
        """Return True if ``file_name`` conforms to artifact naming rules."""
        if artifact_type in _STABLE_ARTIFACTS:
            expected = "series-context.md" if artifact_type == "series_context" else f"{artifact_type}.md"
            return file_name == expected

        if artifact_type in _VERSIONED_ARTIFACTS:
            if artifact_type == "contract":
                match = _CONTRACT_RE.match(file_name)
                return bool(match) and int(match.group(1)) >= 1
            if artifact_type == "fix_contract":
                match = _FIX_CONTRACT_RE.match(file_name)
                return bool(match) and int(match.group(1)) >= 1
            if artifact_type == "plan_validation":
                match = _PLAN_VALIDATION_RE.match(file_name)
                return bool(match) and int(match.group(1)) >= 1
            match = _VERSIONED_RE.match(file_name)
            if not match:
                return False
            matched_type = match.group(1).replace("-", "_")
            round_num = int(match.group(2))
            return matched_type == artifact_type and round_num >= 1

        # If no artifact_type given, check against all known patterns.
        if file_name in ("intent.md", "series-context.md", "research.md", "brief.md", "final.md"):
            return True
        if _CONTRACT_RE.match(file_name):
            return True
        if _FIX_CONTRACT_RE.match(file_name):
            return True
        if _PLAN_VALIDATION_RE.match(file_name):
            return True
        match = _VERSIONED_RE.match(file_name)
        if match:
            return int(match.group(2)) >= 1

        return False

    def is_versioned(self, artifact_type: str) -> bool:
        """Return True if the artifact type is versioned by round."""
        return artifact_type in _VERSIONED_ARTIFACTS

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def write_artifact(
        self,
        slug: str,
        artifact_type: str,
        content: str,
        round: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Path:
        """Write an artifact file, creating directories as needed.

        Raises:
            ValueError: If the artifact type is unknown or round is missing for
                a versioned artifact.
        """
        path = self.artifact_path(slug, artifact_type, round=round)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

        # Persist metadata sidecar if provided.
        if metadata:
            sidecar = path.with_name(f"{path.name}.meta.json")
            sidecar.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")

        return path

    def read_artifact(self, slug: str, artifact_type: str, round: int | None = None) -> str:
        """Read an artifact file.

        Raises:
            FileNotFoundError: If the artifact does not exist.
        """
        path = self.artifact_path(slug, artifact_type, round=round)
        if path.exists():
            return path.read_text(encoding="utf-8")
        raise FileNotFoundError(f"Artifact not found: {path}")

    def artifact_exists(self, slug: str, artifact_type: str, round: int | None = None) -> bool:
        """Return True if the artifact file exists.

        Checks canonical path first, then compatibility paths used by older
        runtime layouts.
        """
        path = self.artifact_path(slug, artifact_type, round=round)
        return path.exists()

    def list_artifacts(self, slug: str) -> list[ArtifactMetadata]:
        """List all artifacts for a slug."""
        results: list[ArtifactMetadata] = []
        seen: set[tuple[str, int | None]] = set()
        article_dir = self._article_dir(slug)
        if not article_dir.exists():
            return []
        for path in article_dir.iterdir():
            if not path.is_file():
                continue

            name = path.name
            artifact_type: str | None = None
            round_num: int | None = None

            if name in ("intent.md", "series-context.md", "research.md", "brief.md", "final.md"):
                artifact_type = "series_context" if name == "series-context.md" else name.replace(".md", "")
            elif _CONTRACT_RE.match(name):
                match = _CONTRACT_RE.match(name)
                artifact_type = "contract"
                round_num = int(match.group(1))
            elif _FIX_CONTRACT_RE.match(name):
                match = _FIX_CONTRACT_RE.match(name)
                artifact_type = "fix_contract"
                round_num = int(match.group(1))
            elif _PLAN_VALIDATION_RE.match(name):
                match = _PLAN_VALIDATION_RE.match(name)
                artifact_type = "plan_validation"
                round_num = int(match.group(1))
            else:
                match = _VERSIONED_RE.match(name)
                if match:
                    artifact_type = match.group(1).replace("-", "_")
                    round_num = int(match.group(2))

            if artifact_type:
                key = (artifact_type, round_num)
                if key in seen:
                    continue
                seen.add(key)
                results.append(
                    ArtifactMetadata(
                        artifact_type=artifact_type,
                        file_name=name,
                        round=round_num,
                    )
                )

        results.sort(key=lambda a: (a.artifact_type, a.round or 0))
        return results

    def delete_artifact(self, slug: str, artifact_type: str, round: int | None = None) -> None:
        """Delete an artifact file if it exists."""
        path = self.artifact_path(slug, artifact_type, round=round)
        if path.exists():
            path.unlink()

    # ------------------------------------------------------------------
    # Convenience helpers
    # ------------------------------------------------------------------

    def read_review_verdict(self, slug: str, round: int) -> str | None:
        """Parse the verdict from a review artifact.

        Expects the first line to contain ``VERDICT: PASS`` or ``VERDICT: FAIL``.
        Returns None if the file is missing or the verdict cannot be parsed.
        """
        try:
            content = self.read_artifact(slug, "review", round=round)
        except FileNotFoundError:
            return None

        for line in content.splitlines():
            stripped = line.strip()
            upper = stripped.upper()
            if upper.startswith("VERDICT:") or upper.startswith("VERDICT："):
                verdict = stripped.split(":", 1)[-1].split("：", 1)[-1].strip().upper()
                if verdict in ("PASS", "FAIL"):
                    return verdict
            if stripped.startswith("结论：") or stripped.startswith("结论:"):
                verdict = stripped.split("：", 1)[-1].split(":", 1)[-1].strip().lower()
                if verdict in ("通过", "pass"):
                    return "PASS"
                if verdict in ("不通过", "fail", "failed"):
                    return "FAIL"

        # Heuristics for markdown-style review summaries.
        lowered = content.lower()
        if "整体判定" in content or "overall verdict" in lowered:
            if any(token in content for token in ("不通过", "阻塞", "BLOCKED")):
                return "FAIL"
            if any(token in content for token in ("通过", "✅")):
                return "PASS"
        return None

    def read_review_suggested_rewrite(self, slug: str, round: int) -> bool:
        """Parse optional structured rewrite suggestion from review artifact.

        Recognized lines:
        - suggested_rewrite: true|false
        - rewrite_required: true|false
        """
        try:
            content = self.read_artifact(slug, "review", round=round)
        except FileNotFoundError:
            return False

        for line in content.splitlines():
            m = _BOOL_FIELD_RE.match(line.strip())
            if not m:
                continue
            field = m.group(1).lower()
            value = m.group(2).lower() == "true"
            # rewrite_required is stronger than suggested_rewrite.
            if field == "rewrite_required":
                return value
            if field == "suggested_rewrite":
                return value
        return False

    def read_fact_check_risk(self, slug: str, round: int) -> str | None:
        """Parse the overall risk from a fact-check artifact.

        Expects a line matching ``总体风险：low/medium/high`` or
        ``Overall risk: low/medium/high``.
        Returns None if the file is missing or the risk cannot be parsed.
        """
        try:
            content = self.read_artifact(slug, "fact_check", round=round)
        except FileNotFoundError:
            return None

        for line in content.splitlines():
            stripped = line.strip()
            # Match plain and markdown-decorated labels, e.g.:
            # - 总体风险：low
            # - **总体风险：** low
            # - Overall risk: medium
            # - Risk: high
            match = _FACT_RISK_RE.search(stripped)
            if match:
                return match.group(1).lower()
        return None

    def read_research_source_count(self, slug: str) -> int | None:
        """Parse source count from research artifact.

        Supports either:
        - explicit line: 搜索来源数量：N
        - fallback: count markdown links in the document
        """
        try:
            content = self.read_artifact(slug, "research")
        except FileNotFoundError:
            return None

        for line in content.splitlines():
            match = _RESEARCH_SOURCE_COUNT_RE.search(line)
            if match:
                return int(match.group(1))

        return len(_MD_LINK_RE.findall(content))

    def research_declares_insufficient(self, slug: str) -> bool:
        """Return True only when research memo explicitly marks itself insufficient.

        Accepted explicit formats:
        - ``research_status: sufficient|insufficient``
        - ``status: sufficient|insufficient``
        - section ``是否足够进入 Planner`` followed by a line containing
          ``sufficient`` or ``insufficient``.
        """
        try:
            content = self.read_artifact(slug, "research")
        except FileNotFoundError:
            return False
        lines = content.splitlines()

        # 1) Explicit status line.
        for raw in lines:
            match = _RESEARCH_STATUS_LINE_RE.match(raw.strip())
            if not match:
                continue
            return match.group(2).lower() == "insufficient"

        # 2) Explicit section marker + next non-empty status line.
        marker_idx: int | None = None
        for idx, raw in enumerate(lines):
            if "是否足够进入 Planner" in raw:
                marker_idx = idx
                break
        if marker_idx is not None:
            for raw in lines[marker_idx + 1:]:
                token = raw.strip().strip("`").strip("*").strip().lower()
                if not token:
                    continue
                if token in {"sufficient", "insufficient"}:
                    return token == "insufficient"
                break

        return False

    # ------------------------------------------------------------------
    # Structured artifact readers (M6 contract-first workflow)
    # ------------------------------------------------------------------

    def read_contract(self, slug: str, round: int) -> dict[str, Any] | None:
        """Read and parse contract-v{round}.json.

        Returns None if the file is missing or cannot be parsed.
        """
        try:
            content = self.read_artifact(slug, "contract", round=round)
        except FileNotFoundError:
            return None
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return None

    def read_fix_contract(self, slug: str, round: int) -> dict[str, Any] | None:
        """Read and parse fix-contract-v{round}.json.

        Returns None if the file is missing or cannot be parsed.
        """
        try:
            content = self.read_artifact(slug, "fix_contract", round=round)
        except FileNotFoundError:
            return None
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return None

    def read_plan_validation_result(self, slug: str, validation_round: int) -> dict[str, Any] | None:
        """Read and parse plan-validation-v{validation_round}.md structured block.

        Expects a fenced JSON block inside the markdown. Returns the parsed
        dict or None if missing or unparseable.
        """
        try:
            content = self.read_artifact(slug, "plan_validation", round=validation_round)
        except FileNotFoundError:
            return None
        return _extract_fenced_json(content)

    def read_plan_validation_for_article_round(self, slug: str, round: int) -> dict[str, Any] | None:
        """Read the canonical plan validation for an article round.

        Plan validation artifacts are named by article round:
        ``plan-validation-v{round}.md``. Validation attempt counters are workflow
        state, not artifact path selectors.
        """
        return self.read_plan_validation_result(slug, round)

    def read_structured_review_result(self, slug: str, round: int) -> dict[str, Any] | None:
        """Read and parse review-v{round}.md structured JSON block.

        Falls back to prose parsing if no fenced JSON block is found.
        Returns a normalized dict with at least ``verdict`` and ``failed_items``.
        """
        try:
            content = self.read_artifact(slug, "review", round=round)
        except FileNotFoundError:
            return None

        structured = _extract_fenced_json(content)
        if structured is not None:
            return structured

        # Legacy fallback: build a minimal structured result from prose.
        verdict = self.read_review_verdict(slug, round)
        suggested_rewrite = self.read_review_suggested_rewrite(slug, round)
        if verdict is None:
            return None
        return {
            "review_version": "review_result_v1",
            "verdict": verdict,
            "score": None,
            "suggested_rewrite": suggested_rewrite,
            "failed_items": [],
        }

    def read_structured_fact_check_result(self, slug: str, round: int) -> dict[str, Any] | None:
        """Read and parse fact-check-v{round}.md structured JSON block.

        Falls back to prose parsing if no fenced JSON block is found.
        Returns a normalized dict with at least ``risk_level`` and ``failed_items``.
        """
        try:
            content = self.read_artifact(slug, "fact_check", round=round)
        except FileNotFoundError:
            return None

        structured = _extract_fenced_json(content)
        if structured is not None:
            return structured

        # Legacy fallback: build a minimal structured result from prose.
        risk = self.read_fact_check_risk(slug, round)
        if risk is None:
            return None
        return {
            "fact_check_version": "fact_check_result_v1",
            "risk_level": risk,
            "required_rewrite": risk in ("medium", "high"),
            "checked_claims": [],
            "failed_items": [],
        }


# ------------------------------------------------------------------
# Private helpers
# ------------------------------------------------------------------

_FENCED_JSON_RE = re.compile(r"```json\s*(.*?)\s*```", re.DOTALL)


def _extract_fenced_json(content: str) -> dict[str, Any] | None:
    """Extract the first fenced JSON block from markdown content."""
    match = _FENCED_JSON_RE.search(content)
    if not match:
        return None
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
