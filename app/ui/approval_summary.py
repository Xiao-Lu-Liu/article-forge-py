"""Helpers for rendering approval-related summaries."""

from __future__ import annotations

from app.workflows.article.intent_clarification import extract_intent_protocol_metadata


def extract_intent_structured_summary(payload: dict[str, object]) -> dict[str, object] | None:
    """Return structured intent summary from an approval payload when available."""
    content = str(payload.get("content") or payload.get("content_preview") or "").strip()
    if not content:
        return None
    metadata = extract_intent_protocol_metadata(content)
    if not metadata:
        return None
    return {
        "intent_status": metadata.get("intent_status"),
        "questions_count": metadata.get("questions_count"),
        "recommended_option_id": metadata.get("recommended_option_id"),
    }
