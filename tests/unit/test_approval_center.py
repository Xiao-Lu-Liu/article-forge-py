from app.ui.approval_summary import extract_intent_structured_summary


def test_extract_intent_structured_summary_from_payload_content() -> None:
    payload = {
        "content": (
            "```json\n"
            "{\n"
            '  "protocol_version": "intent_v2",\n'
            '  "intent_status": "needs_clarification",\n'
            '  "can_proceed": false,\n'
            '  "questions": ["Q1", "Q2"],\n'
            '  "recommended_option_id": "A"\n'
            "}\n"
            "```"
        )
    }
    summary = extract_intent_structured_summary(payload)
    assert summary is not None
    assert summary["intent_status"] == "needs_clarification"
    assert summary["questions_count"] == 2
    assert summary["recommended_option_id"] == "A"


def test_extract_intent_structured_summary_returns_none_without_structured_content() -> None:
    payload = {"content_preview": "plain text without json"}
    assert extract_intent_structured_summary(payload) is None
