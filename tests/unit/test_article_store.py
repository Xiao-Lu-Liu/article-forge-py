"""Unit tests for article artifact store."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.storage.article_store import ArticleStore
from app.workflows.article.artifact_paths import artifact_file_name


@pytest.fixture
def store(tmp_path: Path) -> ArticleStore:
    return ArticleStore(base_dir=tmp_path)


class TestArtifactNamingValidation:
    """Pin: article store enforces naming rules for versioned artifacts (M3-D012~M3-D022)."""

    def test_artifact_file_names_share_path_rules(self) -> None:
        assert artifact_file_name("series_context") == "series-context.md"
        assert artifact_file_name("plan", 2) == "plan-v2.md"
        assert artifact_file_name("plan_validation", 2) == "plan-validation-v2.md"
        assert artifact_file_name("fix_contract", 2) == "fix-contract-v2.json"

    def test_stable_artifact_names(self, store: ArticleStore) -> None:
        assert store.validate_artifact_name("intent.md", "intent")
        assert store.validate_artifact_name("series-context.md", "series_context")
        assert store.validate_artifact_name("research.md", "research")
        assert store.validate_artifact_name("brief.md", "brief")
        assert store.validate_artifact_name("final.md", "final")

    def test_versioned_artifact_names(self, store: ArticleStore) -> None:
        assert store.validate_artifact_name("plan-v1.md", "plan")
        assert store.validate_artifact_name("draft-v2.md", "draft")
        assert store.validate_artifact_name("review-v3.md", "review")
        assert store.validate_artifact_name("fact-check-v1.md", "fact_check")

    def test_invalid_versioned_names(self, store: ArticleStore) -> None:
        assert not store.validate_artifact_name("plan.md", "plan")
        assert not store.validate_artifact_name("draft-v0.md", "draft")
        assert not store.validate_artifact_name("review.md", "review")

    def test_unknown_type_returns_false(self, store: ArticleStore) -> None:
        assert not store.validate_artifact_name("unknown.txt")


class TestArtifactCrud:
    """Pin: article store can create, read, update, delete artifacts."""

    def test_write_and_read_stable_artifact(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "intent", "# Intent\nWrite about Python.")
        content = store.read_artifact("my-article", "intent")
        assert content == "# Intent\nWrite about Python."

    def test_write_and_read_versioned_artifact(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "plan", "# Plan v1", round=1)
        content = store.read_artifact("my-article", "plan", round=1)
        assert content == "# Plan v1"

    def test_json_artifact_metadata_does_not_overwrite_artifact(self, store: ArticleStore) -> None:
        store.write_artifact(
            "my-article",
            "fix_contract",
            '{"round":2,"source_round":1}',
            round=2,
            metadata={"produced_by": "orchestrator"},
        )

        assert store.read_fix_contract("my-article", 2) == {"round": 2, "source_round": 1}
        assert store.artifact_path("my-article", "fix_contract", round=2).with_name(
            "fix-contract-v2.json.meta.json"
        ).exists()

    def test_read_missing_artifact_raises(self, store: ArticleStore) -> None:
        with pytest.raises(FileNotFoundError):
            store.read_artifact("my-article", "intent")

    def test_artifact_exists(self, store: ArticleStore) -> None:
        assert not store.artifact_exists("my-article", "intent")
        store.write_artifact("my-article", "intent", "content")
        assert store.artifact_exists("my-article", "intent")

    def test_list_artifacts(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "intent", "i")
        store.write_artifact("my-article", "series_context", "s")
        store.write_artifact("my-article", "brief", "b")
        store.write_artifact("my-article", "plan", "p1", round=1)
        store.write_artifact("my-article", "plan", "p2", round=2)

        artifacts = store.list_artifacts("my-article")
        types = {a.artifact_type for a in artifacts}
        assert types == {"intent", "series_context", "brief", "plan"}

    def test_list_artifacts_rounds_are_tracked(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "plan", "p1", round=1)
        store.write_artifact("my-article", "plan", "p2", round=2)

        artifacts = store.list_artifacts("my-article")
        plan_artifacts = [a for a in artifacts if a.artifact_type == "plan"]
        rounds = {a.round for a in plan_artifacts}
        assert rounds == {1, 2}

    def test_delete_artifact(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "intent", "content")
        assert store.artifact_exists("my-article", "intent")
        store.delete_artifact("my-article", "intent")
        assert not store.artifact_exists("my-article", "intent")


class TestReviewVerdictParsing:
    """Pin: article store parses review verdict from artifact content."""

    def test_parse_pass_verdict(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "review", "VERDICT: PASS\nGood work.", round=1)
        assert store.read_review_verdict("my-article", 1) == "PASS"

    def test_parse_fail_verdict(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "review", "VERDICT: FAIL\nNeeds work.", round=1)
        assert store.read_review_verdict("my-article", 1) == "FAIL"

    def test_parse_missing_verdict(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "review", "No verdict here.", round=1)
        assert store.read_review_verdict("my-article", 1) is None

    def test_parse_missing_file(self, store: ArticleStore) -> None:
        assert store.read_review_verdict("my-article", 1) is None

    def test_parse_review_suggested_rewrite_true(self, store: ArticleStore) -> None:
        store.write_artifact(
            "my-article",
            "review",
            "VERDICT: PASS\nsuggested_rewrite: true\n",
            round=1,
        )
        assert store.read_review_suggested_rewrite("my-article", 1) is True

    def test_parse_review_rewrite_required_true(self, store: ArticleStore) -> None:
        store.write_artifact(
            "my-article",
            "review",
            "VERDICT: PASS\nrewrite_required: true\n",
            round=1,
        )
        assert store.read_review_suggested_rewrite("my-article", 1) is True

    def test_parse_review_suggested_rewrite_default_false(self, store: ArticleStore) -> None:
        store.write_artifact(
            "my-article",
            "review",
            "VERDICT: PASS\n",
            round=1,
        )
        assert store.read_review_suggested_rewrite("my-article", 1) is False


class TestFactCheckRiskParsing:
    """Pin: article store parses fact-check risk from artifact content."""

    def test_parse_low_risk(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "fact_check", "总体风险：low\n", round=1)
        assert store.read_fact_check_risk("my-article", 1) == "low"

    def test_parse_medium_risk(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "fact_check", "Overall risk: medium\n", round=1)
        assert store.read_fact_check_risk("my-article", 1) == "medium"

    def test_parse_high_risk(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "fact_check", "Risk: high\n", round=1)
        assert store.read_fact_check_risk("my-article", 1) == "high"

    def test_parse_markdown_bold_risk_label(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "fact_check", "- **总体风险：** low\n", round=1)
        assert store.read_fact_check_risk("my-article", 1) == "low"

    def test_parse_missing_risk(self, store: ArticleStore) -> None:
        store.write_artifact("my-article", "fact_check", "No risk label.\n", round=1)
        assert store.read_fact_check_risk("my-article", 1) is None


class TestResearchSufficiencyParsing:
    """Pin: research insufficiency is driven by explicit status, not keywords."""

    def test_research_status_line_sufficient(self, store: ArticleStore) -> None:
        store.write_artifact(
            "my-article",
            "research",
            "# Research Memo\nresearch_status: sufficient\n",
        )
        assert store.research_declares_insufficient("my-article") is False

    def test_research_status_line_insufficient(self, store: ArticleStore) -> None:
        store.write_artifact(
            "my-article",
            "research",
            "# Research Memo\nstatus: insufficient\n",
        )
        assert store.research_declares_insufficient("my-article") is True

    def test_research_section_marker_with_sufficient_token(self, store: ArticleStore) -> None:
        store.write_artifact(
            "my-article",
            "research",
            "# Research Memo\n## 是否足够进入 Planner\n\n`sufficient`\n",
        )
        assert store.research_declares_insufficient("my-article") is False

    def test_research_with_evidence_gap_but_explicit_sufficient_is_not_blocked(self, store: ArticleStore) -> None:
        store.write_artifact(
            "my-article",
            "research",
            "# Research Memo\n\n## 证据缺口\n- 缺少中文案例\n\n## 是否足够进入 Planner\n\n`sufficient`\n",
        )
        assert store.research_declares_insufficient("my-article") is False
