from __future__ import annotations

from typing import Any

import httpx

from app.llm.base import Message
from app.llm.openai_compatible import OpenAICompatibleProvider


def test_openai_compatible_provider_uses_configured_model_when_not_overridden(
    monkeypatch,
) -> None:
    monkeypatch.setenv("AFPY_LLM_STREAM_ENABLED", "false")
    captured_payload: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        def __enter__(self) -> "FakeClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(
            self,
            url: str,
            headers: dict[str, str],
            json: dict[str, Any],
        ) -> httpx.Response:
            captured_payload.update(json)
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "ok"}}]},
            )

    monkeypatch.setattr(httpx, "Client", FakeClient)

    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        api_key="test-key",
        model="kimi-k2.6",
    )

    provider.run_turn(
        messages=[Message(role="user", content="hello")],
        tools=[],
        model=None,
    )

    assert captured_payload["model"] == "kimi-k2.6"


def test_openai_compatible_provider_allows_explicit_model_override(
    monkeypatch,
) -> None:
    monkeypatch.setenv("AFPY_LLM_STREAM_ENABLED", "false")
    captured_payload: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        def __enter__(self) -> "FakeClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(
            self,
            url: str,
            headers: dict[str, str],
            json: dict[str, Any],
        ) -> httpx.Response:
            captured_payload.update(json)
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "ok"}}]},
            )

    monkeypatch.setattr(httpx, "Client", FakeClient)

    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        api_key="test-key",
        model="kimi-k2.6",
    )

    provider.run_turn(
        messages=[Message(role="user", content="hello")],
        tools=[],
        model="custom-model",
    )

    assert captured_payload["model"] == "custom-model"


def test_openai_compatible_provider_adds_reasoning_content_for_tool_calls(
    monkeypatch,
) -> None:
    monkeypatch.setenv("AFPY_LLM_STREAM_ENABLED", "false")
    captured_payload: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        def __enter__(self) -> "FakeClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(
            self,
            url: str,
            headers: dict[str, str],
            json: dict[str, Any],
        ) -> httpx.Response:
            captured_payload.update(json)
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "ok"}}]},
            )

    monkeypatch.setattr(httpx, "Client", FakeClient)

    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        api_key="test-key",
        model="kimi-k2.6",
    )

    provider.run_turn(
        messages=[
            Message(
                role="assistant",
                content="",
                tool_calls=[
                    {
                        "id": "fs_write:0",
                        "type": "function",
                        "function": {
                            "name": "fs_write",
                            "arguments": "{\"path\":\"x\",\"content\":\"y\"}",
                        },
                    }
                ],
            )
        ],
        tools=[],
        model=None,
    )

    sent_msg = captured_payload["messages"][0]
    assert sent_msg["tool_calls"][0]["id"] == "fs_write:0"
    assert "reasoning_content" in sent_msg
    assert sent_msg["reasoning_content"] == ""


def test_openai_compatible_provider_uses_configured_timeout(monkeypatch) -> None:
    seen_timeout: dict[str, Any] = {}
    monkeypatch.setenv("AFPY_LLM_STREAM_ENABLED", "false")

    class FakeClient:
        def __init__(self, timeout: Any) -> None:
            seen_timeout["value"] = timeout

        def __enter__(self) -> "FakeClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(
            self,
            url: str,
            headers: dict[str, str],
            json: dict[str, Any],
        ) -> httpx.Response:
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setenv("AFPY_LLM_TIMEOUT_SECONDS", "321")
    monkeypatch.setattr(httpx, "Client", FakeClient)

    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        api_key="test-key",
        model="kimi-k2.6",
    )
    provider.run_turn(messages=[Message(role="user", content="hello")], tools=[], model=None)

    timeout = seen_timeout["value"]
    assert isinstance(timeout, httpx.Timeout)
    assert timeout.connect == 321.0
    assert timeout.read == 321.0
    assert timeout.write == 321.0
    assert timeout.pool == 321.0


def test_openai_compatible_provider_retries_transport_error(monkeypatch) -> None:
    attempts = {"count": 0}
    monkeypatch.setenv("AFPY_LLM_STREAM_ENABLED", "false")

    class FakeClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        def __enter__(self) -> "FakeClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(
            self,
            url: str,
            headers: dict[str, str],
            json: dict[str, Any],
        ) -> httpx.Response:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise httpx.ReadTimeout("timed out")
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setenv("AFPY_LLM_MAX_RETRIES", "1")
    monkeypatch.setattr(httpx, "Client", FakeClient)

    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        api_key="test-key",
        model="kimi-k2.6",
    )
    result = provider.run_turn(messages=[Message(role="user", content="hello")], tools=[], model=None)

    assert result.assistant_message == "ok"
    assert attempts["count"] == 2


def test_openai_compatible_provider_uses_granular_timeouts(monkeypatch) -> None:
    seen_timeout: dict[str, Any] = {}
    monkeypatch.setenv("AFPY_LLM_STREAM_ENABLED", "false")
    monkeypatch.setenv("AFPY_LLM_TIMEOUT_SECONDS", "180")
    monkeypatch.setenv("AFPY_LLM_TIMEOUT_CONNECT_SECONDS", "5")
    monkeypatch.setenv("AFPY_LLM_TIMEOUT_READ_SECONDS", "600")
    monkeypatch.setenv("AFPY_LLM_TIMEOUT_WRITE_SECONDS", "15")
    monkeypatch.setenv("AFPY_LLM_TIMEOUT_POOL_SECONDS", "2")

    class FakeClient:
        def __init__(self, timeout: Any) -> None:
            seen_timeout["value"] = timeout

        def __enter__(self) -> "FakeClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(
            self,
            url: str,
            headers: dict[str, str],
            json: dict[str, Any],
        ) -> httpx.Response:
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(httpx, "Client", FakeClient)
    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        api_key="test-key",
        model="kimi-k2.6",
    )
    provider.run_turn(messages=[Message(role="user", content="hello")], tools=[], model=None)
    timeout = seen_timeout["value"]
    assert isinstance(timeout, httpx.Timeout)
    assert timeout.connect == 5
    assert timeout.read == 600
    assert timeout.write == 15
    assert timeout.pool == 2


def test_openai_compatible_provider_invalid_granular_timeout_falls_back(monkeypatch) -> None:
    monkeypatch.setenv("AFPY_LLM_STREAM_ENABLED", "false")
    monkeypatch.setenv("AFPY_LLM_TIMEOUT_SECONDS", "120")
    monkeypatch.setenv("AFPY_LLM_TIMEOUT_CONNECT_SECONDS", "bad")
    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        api_key="test-key",
        model="kimi-k2.6",
    )
    assert provider.timeout.connect == 120


def test_openai_compatible_provider_streaming_path(monkeypatch) -> None:
    class FakeStreamResponse:
        status_code = 200
        text = ""

        def __enter__(self) -> "FakeStreamResponse":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def iter_lines(self) -> list[str]:
            return [
                'data: {"choices":[{"delta":{"content":"hel"},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{"content":"lo"},"finish_reason":"stop"}]}',
                "data: [DONE]",
            ]

    class FakeClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        def __enter__(self) -> "FakeClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def stream(self, *args: Any, **kwargs: Any) -> FakeStreamResponse:
            return FakeStreamResponse()

    monkeypatch.setenv("AFPY_LLM_STREAM_ENABLED", "true")
    monkeypatch.setattr(httpx, "Client", FakeClient)
    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        api_key="test-key",
        model="kimi-k2.6",
    )
    result = provider.run_turn(messages=[Message(role="user", content="hello")], tools=[], model=None)
    assert result.assistant_message == "hello"


def test_openai_compatible_provider_stream_fallbacks_to_non_stream(monkeypatch) -> None:
    captured_payload: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        def __enter__(self) -> "FakeClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def stream(self, *args: Any, **kwargs: Any) -> Any:
            raise ValueError("broken stream payload")

        def post(
            self,
            url: str,
            headers: dict[str, str],
            json: dict[str, Any],
        ) -> httpx.Response:
            captured_payload.update(json)
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setenv("AFPY_LLM_STREAM_ENABLED", "true")
    monkeypatch.setattr(httpx, "Client", FakeClient)
    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        api_key="test-key",
        model="kimi-k2.6",
    )
    result = provider.run_turn(messages=[Message(role="user", content="hello")], tools=[], model=None)
    assert result.assistant_message == "ok"
    assert captured_payload["stream"] is False
