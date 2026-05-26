from __future__ import annotations

import pytest

from app.workflows.article.artifact_paths import artifact_relative_path


def test_artifact_relative_path_for_stable_artifact() -> None:
    assert artifact_relative_path("my-article", "intent") == "articles/my-article/intent.md"


def test_artifact_relative_path_for_versioned_artifact() -> None:
    assert artifact_relative_path("my-article", "draft", 2) == "articles/my-article/draft-v2.md"


def test_artifact_relative_path_requires_round_for_versioned() -> None:
    with pytest.raises(ValueError, match="requires a round number"):
        artifact_relative_path("my-article", "review")

