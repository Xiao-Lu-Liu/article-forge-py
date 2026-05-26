"""Unit tests for PromptComposer."""

from __future__ import annotations

import pytest

from app.workflows.article.skills.prompt_composer import PromptComposer


class TestPromptComposer:
    def test_compose_injects_skill_sections(self) -> None:
        base = "Base prompt."
        skill = "Skill instruction."
        result, warning = PromptComposer.compose(base, skill, "my-skill")
        assert "Base prompt." in result
        assert "Skill Instructions (skill: my-skill)" in result
        assert "Skill instruction." in result
        assert warning is None

    def test_compose_preserves_base_prompt_authority(self) -> None:
        base = "Base comes first."
        skill = "Skill comes second."
        result, _ = PromptComposer.compose(base, skill, "s")
        base_pos = result.index("Base comes first.")
        skill_pos = result.index("Skill comes second.")
        assert base_pos < skill_pos

    def test_compose_truncates_when_too_long(self, tmp_path) -> None:
        import os
        os.environ["AFPY_MAX_PROMPT_CHARS"] = "120"
        base = "Base prompt."
        skill = "x" * 200
        result, warning = PromptComposer.compose(base, skill, "s")
        # result should be at most 120 chars
        assert len(result) <= 120
        assert warning is not None
        assert "TRUNCATED" in result
        del os.environ["AFPY_MAX_PROMPT_CHARS"]

    def test_compose_returns_warning_on_truncate(self, tmp_path) -> None:
        import os
        os.environ["AFPY_MAX_PROMPT_CHARS"] = "120"
        base = "Base."
        skill = "y" * 200
        _, warning = PromptComposer.compose(base, skill, "s")
        assert warning is not None
        assert "truncated" in warning.lower()
        del os.environ["AFPY_MAX_PROMPT_CHARS"]

    def test_compose_no_truncation_when_under_limit(self) -> None:
        base = "Base."
        skill = "Short skill."
        result, warning = PromptComposer.compose(base, skill, "s")
        assert "Short skill." in result
        assert warning is None

    def test_compose_includes_skill_id_header(self) -> None:
        result, _ = PromptComposer.compose("Base", "Skill", "special-id")
        assert "Skill Instructions (skill: special-id)" in result
