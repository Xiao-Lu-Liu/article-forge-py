"""Article workflow input model.

Captures the raw article idea and metadata provided by the user at creation time.
Persisted alongside the workflow run so it survives application restarts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class ArticleWorkflowInput:
    """User-provided input for creating an article workflow.

    Responsibilities:
    - Capture the raw article idea and writing context
    - Validate required fields before workflow creation
    - Serialize to dict for durable persistence

    Not responsible for:
    - Workflow state or stage transitions
    - Artifact storage
    """

    slug: str
    raw_idea: str
    target_reader: str | None = None
    article_type: str | None = None
    series_name: str | None = None
    series_position: str | None = None
    previous_article_slug: str | None = None
    source_materials: str | None = None
    constraints: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dict for JSON persistence."""
        return {
            "slug": self.slug,
            "raw_idea": self.raw_idea,
            "target_reader": self.target_reader,
            "article_type": self.article_type,
            "series_name": self.series_name,
            "series_position": self.series_position,
            "previous_article_slug": self.previous_article_slug,
            "source_materials": self.source_materials,
            "constraints": self.constraints,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ArticleWorkflowInput:
        """Deserialize from a plain dict."""
        return cls(
            slug=data["slug"],
            raw_idea=data["raw_idea"],
            target_reader=data.get("target_reader"),
            article_type=data.get("article_type"),
            series_name=data.get("series_name"),
            series_position=data.get("series_position"),
            previous_article_slug=data.get("previous_article_slug"),
            source_materials=data.get("source_materials"),
            constraints=data.get("constraints"),
            created_at=datetime.fromisoformat(data["created_at"]),
        )

    def validate(self) -> None:
        """Validate required fields.

        Raises:
            ValueError: If raw_idea is empty or whitespace-only.
        """
        if not self.raw_idea or not self.raw_idea.strip():
            raise ValueError("raw_idea cannot be empty or whitespace-only.")
