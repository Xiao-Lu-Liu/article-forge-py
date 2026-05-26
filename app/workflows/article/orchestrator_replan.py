"""Fix-contract and replan orchestration for article workflows.

Encapsulates the business rules for:
- Generating fix-contract-vN.json from previous round diagnostics
- Validating carryover mappings in replan rounds
- Checking whether a round requires contract revision vs plan-only fixes
"""

from __future__ import annotations

import json
import os

from app.storage.article_store import ArticleStore
from app.workflows.article.artifact_paths import artifact_file_name
from app.workflows.article.models import ArticleStage, ArticleWorkflowRun


class ReplanEngine:
    """Deterministic replan orchestration.

    Responsibilities:
    - Build fix-contract artifacts from structured review/fact-check results.
    - Validate that replan plans absorb all previous failed items.
    - Decide whether a validation failure requires contract revision.

    Not responsible for:
    - Event emission (caller handles observability).
    - Checkpoint creation (caller handles workflow pauses).
    """

    def __init__(self, article_store: ArticleStore) -> None:
        self._article_store = article_store

    # ------------------------------------------------------------------
    # Fix contract generation
    # ------------------------------------------------------------------

    def ensure_fix_contract_for_round(
        self, workflow_run: ArticleWorkflowRun
    ) -> tuple[bool, list[dict]]:
        """Create the replan fix contract deterministically from previous diagnostics.

        Returns (success, events) where events is a list of event payloads
        the caller may emit for observability.
        """
        round_num = workflow_run.round
        previous_round = round_num - 1
        expected_ids = self.collect_previous_failed_item_ids(workflow_run)
        if not expected_ids:
            return True, []

        existing_ok, _ = self.validate_fix_contract(
            slug=workflow_run.slug,
            round_num=round_num,
            expected_failed_ids=expected_ids,
        )
        if existing_ok:
            return True, []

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
        source_artifacts = self.expected_fix_contract_source_artifacts(
            workflow_run.slug, round_num
        )
        if not source_artifacts:
            return False, []

        keep_items: list[str] = []
        for source in (review, fact_check):
            for item in source.get("keep_items") or []:
                text = str(item).strip()
                if text and text not in keep_items:
                    keep_items.append(text)

        fix_items: list[dict[str, str]] = []
        fix_items.extend(
            self.fix_contract_items_from_failed_items(
                review.get("failed_items") or [],
                source_artifact=artifact_file_name("review", previous_round),
                verify_by="reviewer",
            )
        )
        fix_items.extend(
            self.fix_contract_items_from_failed_items(
                fact_check.get("failed_items") or [],
                source_artifact=artifact_file_name("fact_check", previous_round),
                verify_by="fact-checker",
            )
        )
        if not fix_items:
            return True, []

        payload = {
            "fix_contract_version": "fix_contract_v1",
            "round": round_num,
            "source_round": previous_round,
            "source_artifacts": source_artifacts,
            "keep_items": keep_items,
            "fix_items": fix_items,
        }
        self._article_store.write_artifact(
            workflow_run.slug,
            "fix_contract",
            json.dumps(payload, ensure_ascii=False, indent=2),
            round=round_num,
            metadata={
                "produced_by": "orchestrator",
                "run_id": workflow_run.latest_run_id or "",
            },
        )
        events = [
            {
                "event_type": "workflow.fix_contract.generated",
                "workflow_run_id": workflow_run.workflow_run_id,
                "slug": workflow_run.slug,
                "round": round_num,
                "source_round": previous_round,
                "failed_item_ids": [item["id"] for item in fix_items],
            }
        ]
        return True, events

    @staticmethod
    def fix_contract_items_from_failed_items(
        failed_items: list[dict],
        *,
        source_artifact: str,
        verify_by: str,
    ) -> list[dict[str, str]]:
        items: list[dict[str, str]] = []
        for item in failed_items:
            item_id = str(item.get("id") or "").strip()
            if not item_id:
                continue
            items.append(
                {
                    "id": item_id,
                    "source_artifact": source_artifact,
                    "verify_by": verify_by,
                    "reason": str(item.get("reason") or "").strip(),
                    "rewrite_instruction": str(
                        item.get("rewrite_instruction")
                        or item.get("replan_instruction")
                        or ""
                    ).strip(),
                }
            )
        return items

    # ------------------------------------------------------------------
    # Contract existence helpers
    # ------------------------------------------------------------------

    def effective_contract_exists(self, slug: str, round_num: int) -> bool:
        return self._latest_contract_round(slug, round_num) is not None

    def expected_fix_contract_source_artifacts(self, slug: str, round_num: int) -> list[str]:
        previous_round = round_num - 1
        sources: list[str] = []
        for artifact_type in ("review", "fact_check"):
            if self._article_store.artifact_exists(slug, artifact_type, round=previous_round):
                sources.append(artifact_file_name(artifact_type, previous_round))
        return sources

    def read_effective_contract(self, slug: str, round_num: int) -> dict | None:
        latest_round = self._latest_contract_round(slug, round_num)
        if latest_round is None:
            return None
        try:
            content = self._article_store.read_artifact(slug, "contract", round=latest_round)
            if content:
                return json.loads(content)
        except (FileNotFoundError, json.JSONDecodeError):
            return None
        return None

    def _latest_contract_round(self, slug: str, round_num: int) -> int | None:
        for candidate_round in range(round_num, 0, -1):
            if self._article_store.artifact_exists(slug, "contract", round=candidate_round):
                return candidate_round
        return None

    @staticmethod
    def plan_validation_requires_contract_revision(failed_items: list[dict]) -> bool:
        for item in failed_items:
            target = str(
                item.get("target") or item.get("failure_target") or ""
            ).lower()
            if target in ("contract", "source_or_intent", "brief"):
                return True
        return False

    # ------------------------------------------------------------------
    # Carryover mapping validation
    # ------------------------------------------------------------------

    def requires_carryover_mapping(self, workflow_run: ArticleWorkflowRun) -> bool:
        if workflow_run.round <= 1:
            return False
        previous_round = workflow_run.round - 1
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
        return bool(
            (review.get("failed_items") or []) or (fact_check.get("failed_items") or [])
        )

    def collect_previous_failed_item_ids(self, workflow_run: ArticleWorkflowRun) -> list[str]:
        previous_round = workflow_run.round - 1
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
        ids: list[str] = []
        for item in (review.get("failed_items") or []):
            item_id = str(item.get("id") or "").strip()
            if item_id:
                ids.append(item_id)
        for item in (fact_check.get("failed_items") or []):
            item_id = str(item.get("id") or "").strip()
            if item_id:
                ids.append(item_id)
        return sorted(set(ids))

    def validate_carryover_mapping(
        self,
        *,
        slug: str,
        round_num: int,
        expected_failed_ids: list[str],
    ) -> tuple[bool, list[str]]:
        try:
            plan = self._article_store.read_artifact(slug, "plan", round=round_num)
        except FileNotFoundError:
            return False, expected_failed_ids
        lowered = plan.lower()
        has_carryover_header = (
            "carryover plan" in lowered
            or "延续计划" in plan
            or "保留项" in plan
            or "问题映射" in plan
        )
        has_keep = (
            "keep as-is" in lowered
            or "keep_items" in lowered
            or "keep items" in lowered
            or "保留" in plan
        )
        has_fix = (
            "fix-now" in lowered
            or "fix items" in lowered
            or "修复项" in plan
            or "failed_items" in lowered
        )
        if not (has_carryover_header and has_keep and has_fix):
            return False, expected_failed_ids

        missing = [item_id for item_id in expected_failed_ids if item_id not in plan]
        fix_ok, fix_missing = self.validate_fix_contract(
            slug=slug,
            round_num=round_num,
            expected_failed_ids=expected_failed_ids,
        )
        return len(missing) == 0 and fix_ok, sorted(set(missing + fix_missing))

    def validate_fix_contract(
        self,
        *,
        slug: str,
        round_num: int,
        expected_failed_ids: list[str],
    ) -> tuple[bool, list[str]]:
        fix_contract = self._article_store.read_fix_contract(slug, round_num)
        if not fix_contract:
            return False, expected_failed_ids

        previous_round = round_num - 1
        source_artifacts = fix_contract.get("source_artifacts") or []
        expected_sources = self.expected_fix_contract_source_artifacts(slug, round_num)
        if (
            int(fix_contract.get("round") or 0) != round_num
            or int(fix_contract.get("source_round") or 0) != previous_round
            or sorted(str(item) for item in source_artifacts) != sorted(expected_sources)
        ):
            return False, expected_failed_ids

        fix_items = fix_contract.get("fix_items") or []
        covered_ids = {str(item.get("id") or "").strip() for item in fix_items}
        missing = [item_id for item_id in expected_failed_ids if item_id not in covered_ids]
        return len(missing) == 0, missing

    @staticmethod
    def count_round_planner_runs(workflow_run: ArticleWorkflowRun) -> int:
        return sum(
            1
            for item in workflow_run.run_history
            if item.agent == "planner"
            and item.stage == ArticleStage.PLAN_READY
            and item.round == workflow_run.round
        )
