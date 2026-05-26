"""Text and context utilities for the article orchestrator.

Pure functions with no external dependencies. Safe to import anywhere
in the workflow layer.
"""

from __future__ import annotations

import re

from app.workflows.article.input import ArticleWorkflowInput


def article_input_has_series_context(article_input: ArticleWorkflowInput) -> bool:
    """Return True if creation input declares a series relationship."""
    return any(
        (value or "").strip()
        for value in (
            article_input.series_name,
            article_input.series_position,
            article_input.previous_article_slug,
        )
    )


def build_series_input_context(article_input: ArticleWorkflowInput) -> str:
    """Build compact series metadata for intent clarification."""
    if not article_input_has_series_context(article_input):
        return ""
    lines = ["Series metadata from workflow creation:"]
    if article_input.series_name:
        lines.append(f"- Series name: {article_input.series_name}")
    if article_input.series_position:
        lines.append(f"- Current article position: {article_input.series_position}")
    if article_input.previous_article_slug:
        lines.append(f"- Previous article slug/path: {article_input.previous_article_slug}")
    lines.append(
        "- Treat this as series continuity input. Do not repeat prior article basics unless needed for handoff."
    )
    return "\n".join(lines)


def extract_markdown_title(content: str) -> str:
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return ""


def extract_markdown_headings(content: str) -> list[str]:
    headings: list[str] = []
    for line in content.splitlines():
        match = re.match(r"^(#{2,3})\s+(.+?)\s*$", line.strip())
        if match:
            headings.append(match.group(2).strip())
    return headings


def excerpt_start(content: str, limit: int = 900) -> str:
    body = "\n".join(line for line in content.splitlines() if line.strip())
    return body[:limit].strip()


def excerpt_end(content: str, limit: int = 900) -> str:
    body = "\n".join(line for line in content.splitlines() if line.strip())
    return body[-limit:].strip()
