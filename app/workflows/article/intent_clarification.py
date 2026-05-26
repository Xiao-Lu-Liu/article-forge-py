"""Intent clarification detection shared by workflow and UI."""

from __future__ import annotations

import json
import re
from typing import Any


CLARIFICATION_MARKERS = [
    "unclear",
    "needs_clarification",
    "need clarification",
    "needs clarification",
    "clarification needed",
    "cannot proceed",
    "can_proceed: false",
    '"can_proceed": false',
    "status: needs",
    '"status": "needs',
    "是否可以进入 research",
    "需要用户",
    "需要你",
    "需要确认",
    "需要澄清",
    "需要先澄清",
    "先澄清",
    "不清楚",
    "不明确",
    "澄清以下问题",
    "仍不清楚",
    "必须先澄清",
    "需要用户至少确认",
    "请确认",
    "可选方向",
    "推荐方向",
    "当前仍不清楚的地方",
]


def extract_intent_clarification_prompt(content: str) -> str | None:
    """Return a user-facing clarification prompt from intent output, if any."""
    structured_prompt = _extract_structured_clarification_prompt(content)
    if structured_prompt:
        return structured_prompt
    if _has_explicit_ready_signal(content):
        return None

    normalized = content.lower()
    if not any(marker in normalized for marker in CLARIFICATION_MARKERS):
        return None
    return _extract_question_section(content) or content.strip() or None


def extract_intent_options(content: str) -> list[dict[str, str]]:
    """Extract structured direction options when present."""
    data = _extract_structured_data(content)
    if not data:
        return []
    options = data.get("options")
    if not isinstance(options, list):
        return []
    extracted: list[dict[str, str]] = []
    for option in options:
        if not isinstance(option, dict):
            continue
        option_id = str(option.get("id", "")).strip()
        title = str(option.get("title", "")).strip()
        tradeoff = str(option.get("tradeoff", "")).strip()
        if not option_id:
            continue
        extracted.append(
            {
                "id": option_id,
                "title": title or option_id,
                "tradeoff": tradeoff,
            }
        )
    return extracted


def extract_recommended_option_id(content: str) -> str | None:
    """Extract a recommended option id from structured payload."""
    data = _extract_structured_data(content)
    if not data:
        return None
    value = data.get("recommended_option_id")
    if value is None:
        return None
    option_id = str(value).strip()
    return option_id or None


def extract_intent_protocol_metadata(content: str) -> dict[str, Any]:
    """Extract structured intent protocol metadata when available."""
    data = _extract_structured_data(content)
    if not data:
        return {}
    protocol_version = str(data.get("protocol_version", "")).strip() or None
    intent_status = str(data.get("intent_status", data.get("status", ""))).strip() or None
    can_proceed = data.get("can_proceed")
    if isinstance(can_proceed, str):
        lowered = can_proceed.strip().lower()
        if lowered in {"true", "yes", "1", "是"}:
            can_proceed = True
        elif lowered in {"false", "no", "0", "否"}:
            can_proceed = False
        else:
            can_proceed = None
    if not isinstance(can_proceed, bool):
        can_proceed = None
    questions = data.get("questions")
    questions_count = 0
    if isinstance(questions, list):
        questions_count = sum(1 for item in questions if str(item).strip())
    elif isinstance(questions, str):
        questions_count = 1 if questions.strip() else 0
    return {
        "protocol_version": protocol_version,
        "intent_status": intent_status,
        "can_proceed": can_proceed,
        "questions_count": questions_count,
        "recommended_option_id": extract_recommended_option_id(content),
    }


def has_intent_structured_block(content: str) -> bool:
    """Return True when content appears to contain a structured JSON payload."""
    return _extract_json_block(content) is not None


def _extract_structured_clarification_prompt(content: str) -> str | None:
    data = _extract_structured_data(content)
    if data:
        status = str(data.get("status", data.get("intent_status", ""))).lower()
        can_proceed = data.get("can_proceed")
        questions = data.get("questions") or data.get("clarifying_questions")
        if (
            status in {"needs_clarification", "unclear", "blocked"}
            or can_proceed is False
        ):
            return _format_questions(questions) or content.strip()

    status_match = re.search(
        r"(?im)^\s*(?:clarification_status|status|intent_status)\s*[:：]\s*([a-z_\-]+)",
        content,
    )
    can_proceed_false = re.search(r"(?im)^\s*can_proceed\s*[:：]\s*(false|no|否)", content)
    if status_match or can_proceed_false:
        status = status_match.group(1).lower() if status_match else ""
        if status in {"needs_clarification", "unclear", "blocked"} or can_proceed_false:
            questions = _extract_question_lines(content)
            return _format_questions(questions) or content.strip()
    return None


def _has_explicit_ready_signal(content: str) -> bool:
    """Return True when content explicitly says clarification is complete."""
    data = _extract_structured_data(content)
    if data:
        status = str(data.get("status", data.get("intent_status", ""))).lower()
        can_proceed = data.get("can_proceed")
        questions = data.get("questions") or data.get("clarifying_questions")
        if can_proceed is True:
            return True
        if status in {"ready", "clear"} and _questions_empty(questions):
            return True

    can_proceed_true = re.search(r"(?im)^\s*can_proceed\s*[:：]\s*(true|yes|是)", content)
    status_ready = re.search(
        r"(?im)^\s*(?:clarification_status|status|intent_status)\s*[:：]\s*(ready|clear)",
        content,
    )
    return bool(can_proceed_true or status_ready)


def _questions_empty(questions: Any) -> bool:
    if questions is None:
        return True
    if isinstance(questions, str):
        stripped = questions.strip().lower()
        return stripped in {"", "none", "n/a", "无", "无。"}
    if isinstance(questions, list):
        return all(not str(q).strip() for q in questions)
    return False


def _extract_structured_data(content: str) -> dict[str, Any] | None:
    json_block = _extract_json_block(content)
    if not json_block:
        return None
    try:
        data = json.loads(json_block)
    except json.JSONDecodeError:
        return None
    if isinstance(data, dict):
        return data
    return None


def _extract_json_block(content: str) -> str | None:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", content, re.DOTALL)
    if fenced:
        return fenced.group(1)
    stripped = content.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped
    return None


def _extract_question_section(content: str) -> str | None:
    section_patterns = [
        r"(?is)((?:##\s*|【)当前仍不清楚的地方(?:】)?.*?)(?:\n##\s|【[^】]+】|$)",
        r"(?is)((?:##\s*|【)需要.*?(?:澄清|确认).*?)(?:\n##\s|【[^】]+】|$)",
        r"(?is)((?:##\s*|【)可选方向(?:】)?.*?)(?:\n##\s|$)",
        r"(?is)(需要用户至少确认[:：].*)$",
    ]
    for pattern in section_patterns:
        match = re.search(pattern, content)
        if match:
            return match.group(1).strip()
    questions = _extract_question_lines(content)
    return _format_questions(questions)


def _extract_question_lines(content: str) -> list[str]:
    lines: list[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if re.match(r"^[-*]\s+", stripped) or re.match(r"^\d+[.)、]\s*", stripped):
            if "？" in stripped or "?" in stripped or "确认" in stripped or "澄清" in stripped:
                lines.append(re.sub(r"^[-*\d.)、\s]+", "", stripped))
    return lines


def _format_questions(questions: Any) -> str | None:
    if isinstance(questions, str):
        return questions.strip() or None
    if isinstance(questions, list) and questions:
        return "\n".join(f"{idx}. {str(q).strip()}" for idx, q in enumerate(questions, start=1) if str(q).strip())
    return None
