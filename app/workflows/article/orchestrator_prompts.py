"""Prompt-building engine for the article workflow orchestrator.

Encapsulates all prompt construction, artifact loading, and series-context
materialisation.  Keeps prompt text engineering separate from state-machine
decision logic.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from app.storage.article_store import ArticleStore
from app.workflows.article.artifact_paths import artifact_file_name
from app.workflows.article.models import ArticleStage, ArticleWorkflowRun
from app.workflows.article.orchestrator_context import (
    article_input_has_series_context,
    build_series_input_context,
    excerpt_end,
    excerpt_start,
    extract_markdown_headings,
    extract_markdown_title,
)

if TYPE_CHECKING:
    from app.workflows.article.input import ArticleWorkflowInput


class PromptBuilder:
    """Build prompts and load artifact context for agent runs.

    Responsibilities:
    - Compose run_input strings for every agent stage.
    - Load draft/review/plan/series content for prompt injection.
    - Generate series-context.md when input declares a series relationship.

    Not responsible for:
    - Deciding which agent runs next (orchestrator).
    - Checkpoint creation or resolution (runtime / checkpoint service).
    """

    def __init__(self, article_store: ArticleStore) -> None:
        self._article_store = article_store

    # ------------------------------------------------------------------
    # Run input composition
    # ------------------------------------------------------------------

    def build_run_input(
        self,
        workflow_run: ArticleWorkflowRun,
        agent_name: str,
        user_input: str,
        article_input: ArticleWorkflowInput | None,
        *,
        contract_exists_fn: callable,
        contract_revision_allowed: bool,
    ) -> str:
        lines = [
            f"Continue workflow '{workflow_run.slug}'.",
            f"Run agent: {agent_name}.",
            f"Current stage: {workflow_run.stage.value}.",
            f"Round: {workflow_run.round}.",
        ]
        if user_input.strip():
            lines.append("")
            lines.append("User input for this step:")
            lines.append(user_input.strip())
        if article_input:
            lines.append(f"Original article idea: {article_input.raw_idea}")
            series_input_context = build_series_input_context(article_input)
            if series_input_context:
                lines.append("")
                lines.append(series_input_context)
        if workflow_run.human_feedback:
            lines.append("")
            lines.append("Human feedback from the previous checkpoint:")
            lines.append(workflow_run.human_feedback)
        series_context = self.load_series_context(workflow_run)
        if series_context and agent_name in {
            "researcher",
            "planner",
            "writer",
            "reviewer",
            "fact_checker",
            "contract_validator",
        }:
            lines.append("")
            lines.append("Series context for this article:")
            lines.append(series_context)
        if agent_name == "planner" and workflow_run.round > 1:
            replan_context = self.build_replan_context(workflow_run)
            if replan_context:
                lines.append("")
                lines.append(replan_context)
        if agent_name == "planner" and workflow_run.stage == ArticleStage.PLAN_READY:
            plan_validation_context = self.build_plan_validation_replan_context(
                workflow_run
            )
            if plan_validation_context:
                lines.append("")
                lines.append(plan_validation_context)
            lines.append("")
            if not contract_exists_fn(workflow_run.slug, workflow_run.round):
                lines.append(
                    f"Current round is blocked because {artifact_file_name('contract', workflow_run.round)} is missing. "
                    f"Write {artifact_file_name('contract', workflow_run.round)} now using fs_write. "
                    f"Keep the existing {artifact_file_name('plan', workflow_run.round)} and {artifact_file_name('brief')} unless the contract cannot align with them. "
                    "Do not answer in prose only; the workflow cannot continue until the contract artifact exists."
                )
            elif contract_revision_allowed:
                lines.append(
                    f"Contract revision is explicitly approved for this step. "
                    f"You may update {artifact_file_name('contract', workflow_run.round)} only where the validation failed item requires "
                    "a baseline change, and you must keep the plan aligned with the revised contract."
                )
            else:
                lines.append(
                    f"Contract is locked for this replan step. Do not write {artifact_file_name('contract', workflow_run.round)}. "
                    f"Only update {artifact_file_name('plan', workflow_run.round)}. "
                    f"Use {artifact_file_name('fix_contract', workflow_run.round)} as read-only system context "
                    "to satisfy the existing contract and close the previous round's diagnostics."
                )

        if agent_name == "contract_validator":
            validation_context = self.build_contract_validation_context(workflow_run)
            if validation_context:
                lines.append("")
                lines.append(validation_context)

        if agent_name == "reviewer":
            draft_content = self.load_reviewer_draft_content(workflow_run)
            if draft_content:
                lines.append("")
                lines.append(
                    "Draft content is provided below for direct review (do not ask user to paste draft again):"
                )
                lines.append(draft_content)
        if agent_name == "fact_checker":
            draft_content = self.load_reviewer_draft_content(workflow_run)
            review_content = self.load_review_content(workflow_run)
            if draft_content:
                lines.append("")
                lines.append("Draft content for fact-check:")
                lines.append(draft_content)
            if review_content:
                lines.append("")
                lines.append("Review content for fact-check:")
                lines.append(review_content)
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Contract validation context
    # ------------------------------------------------------------------

    def build_contract_validation_context(
        self, workflow_run: ArticleWorkflowRun
    ) -> str:
        lines = [
            "Contract validation target for this step:",
            f"- Validate ONLY {artifact_file_name('plan', workflow_run.round)} for round {workflow_run.round}.",
            f"- Write ONLY {artifact_file_name('plan_validation', workflow_run.round)}.",
            "- Do not validate older plan-validation artifacts or previous plan versions as the current target.",
        ]
        contract = self._read_effective_contract(workflow_run.slug, workflow_run.round)
        if contract:
            lines.extend(
                [
                    "",
                    "Effective contract for this round:",
                    "```json",
                    json.dumps(contract, indent=2, ensure_ascii=False),
                    "```",
                ]
            )
        fix_contract = self._article_store.read_fix_contract(
            workflow_run.slug, workflow_run.round
        )
        if fix_contract:
            lines.extend(
                [
                    "",
                    f"Fix contract for round {workflow_run.round}:",
                    "```json",
                    json.dumps(fix_contract, indent=2, ensure_ascii=False),
                    "```",
                ]
            )
        plan_content = self.load_plan_content(workflow_run)
        if plan_content:
            lines.extend(
                [
                    "",
                    f"Current {artifact_file_name('plan', workflow_run.round)} to validate:",
                    plan_content,
                ]
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Artifact loaders
    # ------------------------------------------------------------------

    def load_reviewer_draft_content(self, workflow_run: ArticleWorkflowRun) -> str | None:
        try:
            return self._article_store.read_artifact(
                workflow_run.slug, "draft", round=workflow_run.round
            )
        except FileNotFoundError:
            return None

    def load_review_content(self, workflow_run: ArticleWorkflowRun) -> str | None:
        try:
            return self._article_store.read_artifact(
                workflow_run.slug, "review", round=workflow_run.round
            )
        except FileNotFoundError:
            return None

    def load_plan_content(self, workflow_run: ArticleWorkflowRun) -> str | None:
        try:
            return self._article_store.read_artifact(
                workflow_run.slug, "plan", round=workflow_run.round
            )
        except FileNotFoundError:
            return None

    # ------------------------------------------------------------------
    # Series context
    # ------------------------------------------------------------------

    def ensure_series_context(
        self, workflow_run: ArticleWorkflowRun, article_input: ArticleWorkflowInput | None
    ) -> tuple[bool, dict | None]:
        """Create series-context.md from structured input and previous article artifacts.

        Returns (created, event_payload) where event_payload may be emitted by caller.
        """
        if article_input is None:
            return False, None
        if not article_input_has_series_context(article_input):
            return False, None
        if self._article_store.artifact_exists(workflow_run.slug, "series_context"):
            return False, None
        content = self.build_series_context_artifact(article_input)
        self._article_store.write_artifact(
            workflow_run.slug,
            "series_context",
            content,
            metadata={
                "produced_by": "orchestrator",
                "workflow_run_id": workflow_run.workflow_run_id,
                "source": "ArticleWorkflowInput",
            },
        )
        event_payload = {
            "workflow_run_id": workflow_run.workflow_run_id,
            "slug": workflow_run.slug,
            "series_name": article_input.series_name,
            "series_position": article_input.series_position,
            "previous_article_slug": article_input.previous_article_slug,
        }
        return True, event_payload

    def load_series_context(self, workflow_run: ArticleWorkflowRun) -> str | None:
        try:
            return self._article_store.read_artifact(workflow_run.slug, "series_context")
        except FileNotFoundError:
            return None

    def build_series_context_artifact(
        self, article_input: ArticleWorkflowInput
    ) -> str:
        previous_slug = (article_input.previous_article_slug or "").strip()
        previous_content = self.read_previous_article_content(previous_slug)
        previous_title = extract_markdown_title(previous_content) if previous_content else ""
        previous_headings = (
            extract_markdown_headings(previous_content) if previous_content else []
        )
        previous_intro = excerpt_start(previous_content) if previous_content else ""
        previous_close = excerpt_end(previous_content) if previous_content else ""

        lines = [
            "# Series Context",
            "",
            "## Series Metadata",
            f"- Series name: {article_input.series_name or '未指定'}",
            f"- Current article position: {article_input.series_position or '未指定'}",
            f"- Current article slug: {article_input.slug}",
            f"- Current article goal: {article_input.raw_idea}",
            f"- Previous article slug/path: {previous_slug or '未指定'}",
            "",
            "## Previous Article Snapshot",
        ]
        if previous_content:
            lines.extend(
                [
                    f"- Title: {previous_title or '未识别标题'}",
                    f"- Source artifact: {previous_slug}",
                    "",
                    "### Covered Headings",
                ]
            )
            lines.extend(f"- {heading}" for heading in previous_headings[:12])
            lines.extend(
                [
                    "",
                    "### Opening Excerpt",
                    previous_intro or "无",
                    "",
                    "### Closing Excerpt",
                    previous_close or "无",
                ]
            )
        else:
            lines.extend(
                [
                    "- No previous article artifact was found. Use only the explicit series metadata above.",
                ]
            )

        lines.extend(
            [
                "",
                "## Continuity Requirements",
                "- Brief must state the current article's position in the series.",
                "- Plan must include a Series Continuity section with: inherit, avoid repeating, and new contribution.",
                "- Writer should use at most a short handoff paragraph from the previous article; do not restate previous basics as the main content.",
                "- Reviewer must check whether the draft repeats prior article content or breaks series boundaries.",
            ]
        )
        return "\n".join(lines).strip() + "\n"

    def read_previous_article_content(self, previous_slug_or_path: str) -> str | None:
        if not previous_slug_or_path:
            return None
        candidate = previous_slug_or_path.strip()
        try:
            if self._article_store.artifact_exists(candidate, "final"):
                return self._article_store.read_artifact(candidate, "final")
            artifacts = self._article_store.list_artifacts(candidate)
            draft_rounds = sorted(
                artifact.round
                for artifact in artifacts
                if artifact.artifact_type == "draft" and artifact.round is not None
            )
            if draft_rounds:
                return self._article_store.read_artifact(
                    candidate, "draft", round=draft_rounds[-1]
                )
        except (FileNotFoundError, ValueError):
            pass

        path = self._article_store.base_dir / candidate
        try:
            resolved_base = self._article_store.base_dir.resolve()
            resolved_path = path.resolve()
        except OSError:
            return None
        if not resolved_path.is_relative_to(resolved_base):
            return None
        if resolved_path.is_file() and resolved_path.suffix.lower() in {".md", ".txt"}:
            return resolved_path.read_text(encoding="utf-8")
        return None

    # ------------------------------------------------------------------
    # Replan context builders
    # ------------------------------------------------------------------

    def build_plan_validation_replan_context(
        self, workflow_run: ArticleWorkflowRun
    ) -> str:
        validation = self._article_store.read_plan_validation_for_article_round(
            workflow_run.slug, workflow_run.round
        )
        if not validation or str(validation.get("verdict", "")).upper() != "FAIL":
            return ""

        failed_items = validation.get("failed_items") or []
        lines = [
            "Latest plan-validation failed_items to fix:",
            f"- Revise the existing {artifact_file_name('plan', workflow_run.round)} in place; do not rewrite it from scratch by default.",
            "- Preserve sections that are not implicated by failed_items.",
            "- Full rewrite is allowed only when a failed item explicitly requires a structural reset.",
            f"- Failed_items count: {len(failed_items)}.",
        ]
        for item in failed_items:
            item_id = str(item.get("id") or "UNKNOWN")
            target = str(
                item.get("target") or item.get("failure_target") or "plan"
            ).strip()
            severity = str(item.get("severity") or "unknown").strip()
            reason = str(item.get("reason") or "").strip()
            instruction = str(
                item.get("replan_instruction") or item.get("rewrite_instruction") or ""
            ).strip()
            lines.append(
                f"- [{item_id}] target={target} | severity={severity} | reason={reason} | fix={instruction}"
            )

        plan_content = self.load_plan_content(workflow_run)
        if plan_content:
            lines.extend(
                [
                    "",
                    f"Current {artifact_file_name('plan', workflow_run.round)} to revise:",
                    plan_content,
                ]
            )
        return "\n".join(lines)

    def build_replan_context(self, workflow_run: ArticleWorkflowRun) -> str:
        previous_round = max(1, workflow_run.round - 1)
        review = (
            self._article_store.read_structured_review_result(
                workflow_run.slug, previous_round
            )
            or {}
        )
        fact_check = (
            self._article_store.read_structured_fact_check_result(
                workflow_run.slug, previous_round
            )
            or {}
        )

        review_failed = review.get("failed_items") or []
        fact_failed = fact_check.get("failed_items") or []
        source_artifacts = self._expected_fix_contract_source_artifacts(
            workflow_run.slug, workflow_run.round
        )

        lines = [
            "Replan requirements for this round:",
            f"- Build this replan ONLY from {artifact_file_name('review', previous_round)} and {artifact_file_name('fact_check', previous_round)}.",
            f"- Do not carry failed_items from older rounds unless {artifact_file_name('review', previous_round)} or {artifact_file_name('fact_check', previous_round)} reports them again.",
            "- Do NOT rewrite the whole plan by default.",
            "- Keep sections that already worked in previous round.",
            "- Convert each failed item into an explicit fix task with acceptance criteria.",
            f"- The system owns {artifact_file_name('fix_contract', workflow_run.round)}. Read it as the source of truth; do not write it.",
            f"- Previous review verdict: {review.get('verdict', 'UNKNOWN')}.",
            f"- Previous fact-check risk: {fact_check.get('risk_level', 'UNKNOWN')}.",
            f"- Previous review failed_items count: {len(review_failed)}.",
            f"- Previous fact-check failed_items count: {len(fact_failed)}.",
        ]

        if review_failed:
            lines.append("Previous review failed_items to fix:")
            for item in review_failed:
                item_id = str(item.get("id") or "UNKNOWN")
                reason = str(item.get("reason") or "").strip()
                instruction = str(item.get("rewrite_instruction") or "").strip()
                lines.append(f"- [{item_id}] reason={reason} | fix={instruction}")

        if fact_failed:
            lines.append("Previous fact-check failed_items to fix:")
            for item in fact_failed:
                item_id = str(item.get("id") or "UNKNOWN")
                reason = str(item.get("reason") or "").strip()
                instruction = str(item.get("rewrite_instruction") or "").strip()
                lines.append(f"- [{item_id}] reason={reason} | fix={instruction}")

        if source_artifacts:
            lines.append("")
            lines.append(f"Source artifacts: {', '.join(source_artifacts)}")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _read_effective_contract(self, slug: str, round_num: int) -> dict | None:
        for candidate_round in range(round_num, 0, -1):
            try:
                content = self._article_store.read_artifact(
                    slug, "contract", round=candidate_round
                )
                if content:
                    return json.loads(content)
            except (FileNotFoundError, json.JSONDecodeError):
                continue
        return None

    def _expected_fix_contract_source_artifacts(self, slug: str, round_num: int) -> list[str]:
        previous_round = round_num - 1
        sources: list[str] = []
        for artifact_type in ("review", "fact_check"):
            if self._article_store.artifact_exists(slug, artifact_type, round=previous_round):
                sources.append(artifact_file_name(artifact_type, previous_round))
        return sources
