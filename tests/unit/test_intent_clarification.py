from app.workflows.article.intent_clarification import (
    extract_intent_clarification_prompt,
    extract_intent_options,
    extract_intent_protocol_metadata,
    extract_recommended_option_id,
)


def test_extracts_bracketed_unclear_section_from_intent_output():
    content = """
【可选方向】
- 原理综述
- 工程实战

【推荐方向】
建议写成工程实战。

【当前仍不清楚的地方】
1. 目标读者是开发者还是产品经理？
2. 是否需要结合具体框架？
"""

    prompt = extract_intent_clarification_prompt(content)

    assert prompt is not None
    assert "当前仍不清楚的地方" in prompt
    assert "目标读者" in prompt
    assert "具体框架" in prompt


def test_returns_none_when_intent_has_no_clarification_markers():
    content = """
intent_status: ready
can_proceed: true

目标读者：Python 开发者
文章类型：实战
"""

    assert extract_intent_clarification_prompt(content) is None


def test_ready_signal_short_circuits_keyword_markers():
    content = """
intent_status: ready
can_proceed: true

## 当前仍不清楚的地方
- 无。用户已确认方向。
"""
    assert extract_intent_clarification_prompt(content) is None


def test_intent_v2_ready_with_empty_questions_returns_none():
    content = """
```json
{
  "protocol_version": "intent_v2",
  "intent_status": "ready",
  "can_proceed": true,
  "questions": []
}
```

## 当前仍不清楚的地方
- 无
"""
    assert extract_intent_clarification_prompt(content) is None


def test_intent_v2_needs_clarification_returns_questions():
    content = """
```json
{
  "protocol_version": "intent_v2",
  "intent_status": "needs_clarification",
  "can_proceed": false,
  "questions": ["目标读者是开发者还是产品经理？"]
}
```
"""
    prompt = extract_intent_clarification_prompt(content)
    assert prompt is not None
    assert "目标读者" in prompt


def test_extract_intent_options_from_intent_v2_json():
    content = """
```json
{
  "protocol_version": "intent_v2",
  "intent_status": "needs_clarification",
  "can_proceed": false,
  "recommended_option_id": "b",
  "options": [
    {"id": "a", "title": "入门科普", "tradeoff": "覆盖广但深度较浅"},
    {"id": "b", "title": "工程实践", "tradeoff": "更贴近落地但篇幅更长"}
  ]
}
```
"""
    options = extract_intent_options(content)
    assert options == [
        {"id": "a", "title": "入门科普", "tradeoff": "覆盖广但深度较浅"},
        {"id": "b", "title": "工程实践", "tradeoff": "更贴近落地但篇幅更长"},
    ]
    assert extract_recommended_option_id(content) == "b"


def test_extract_intent_options_ignores_invalid_entries():
    content = """
```json
{
  "options": [
    {"id": "", "title": "missing id"},
    {"id": "x"},
    "bad-entry"
  ]
}
```
"""
    assert extract_intent_options(content) == [
        {"id": "x", "title": "x", "tradeoff": ""}
    ]


def test_extract_intent_protocol_metadata_from_intent_v2():
    content = """
```json
{
  "protocol_version": "intent_v2",
  "intent_status": "needs_clarification",
  "can_proceed": false,
  "recommended_option_id": "B"
}
```
"""
    metadata = extract_intent_protocol_metadata(content)
    assert metadata["protocol_version"] == "intent_v2"
    assert metadata["intent_status"] == "needs_clarification"
    assert metadata["can_proceed"] is False
    assert metadata["recommended_option_id"] == "B"
