"""OpenAI-compatible LLM provider for Kimi and other OpenAI-compatible APIs.

Reads configuration from environment variables:
- AFPY_LLM_PROVIDER: provider name (default: openai)
- AFPY_LLM_BASE_URL: API base URL
- AFPY_LLM_API_KEY: API key
- AFPY_LLM_MODEL: model name (default: gpt-4o)
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).parent.parent.parent / ".env")

from app.llm.base import LLMProvider, Message, ModelTurnResult, ProviderError, ToolCall


def get_provider_config() -> dict[str, str]:
    """Read LLM provider configuration from environment variables."""
    return {
        "provider": os.environ.get("AFPY_LLM_PROVIDER", "openai"),
        "base_url": os.environ.get("AFPY_LLM_BASE_URL", "https://api.openai.com/v1"),
        "api_key": os.environ.get("AFPY_LLM_API_KEY", ""),
        "model": os.environ.get("AFPY_LLM_MODEL", "gpt-4o"),
        "timeout_seconds": os.environ.get("AFPY_LLM_TIMEOUT_SECONDS", "180"),
        "timeout_connect_seconds": os.environ.get("AFPY_LLM_TIMEOUT_CONNECT_SECONDS", ""),
        "timeout_read_seconds": os.environ.get("AFPY_LLM_TIMEOUT_READ_SECONDS", ""),
        "timeout_write_seconds": os.environ.get("AFPY_LLM_TIMEOUT_WRITE_SECONDS", ""),
        "timeout_pool_seconds": os.environ.get("AFPY_LLM_TIMEOUT_POOL_SECONDS", ""),
        "max_retries": os.environ.get("AFPY_LLM_MAX_RETRIES", "1"),
        "stream_enabled": os.environ.get("AFPY_LLM_STREAM_ENABLED", "true"),
        "retry_backoff_seconds": os.environ.get("AFPY_LLM_RETRY_BACKOFF_SECONDS", "1"),
    }


def _get_provider_config() -> dict[str, str]:
    """Backward-compatible alias for provider configuration reads."""
    return get_provider_config()


def is_provider_configured() -> bool:
    """Return True if the LLM provider is configured with a non-empty API key."""
    config = get_provider_config()
    return bool(config["api_key"])


class OpenAICompatibleProvider(LLMProvider):
    """OpenAI-compatible LLM provider for Kimi, Groq, and other compatible APIs.

    Responsibilities:
    - Execute LLM turns via OpenAI-compatible API
    - Map request/response to/from LLMProvider types
    - Handle tool call parsing

    Not responsible for:
    - Tool execution (ToolRouter handles that)
    - Session management (SessionManager handles that)
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        provider: str | None = None,
    ) -> None:
        env = get_provider_config()
        self._provider = provider or env["provider"]
        self._base_url = (base_url or env["base_url"]).rstrip("/")
        self._api_key = api_key or env["api_key"]
        self._model = model or env["model"]
        self._timeout_seconds = self._parse_float(env.get("timeout_seconds", "180"), default=180.0)
        self._timeout = self._build_timeout(env)
        self._max_retries = self._parse_int(env.get("max_retries", "1"), default=1)
        self._stream_enabled = self._parse_bool(env.get("stream_enabled", "true"), default=True)
        self._retry_backoff_seconds = self._parse_float(
            env.get("retry_backoff_seconds", "1"),
            default=1.0,
        )

        if not self._api_key:
            raise ProviderError(
                "AFPY_LLM_API_KEY is not set. Configure your API key via "
                "environment variable before stepping workflows."
            )

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str | None = None,
    ) -> ModelTurnResult:
        """Execute one LLM turn via the OpenAI-compatible API."""
        effective_model = model or self._model

        # Build request payload.
        payload: dict[str, Any] = {
            "model": effective_model,
            "messages": [self._message_to_dict(m) for m in messages],
        }

        if tools:
            payload["tools"] = tools

        if self._stream_enabled:
            payload["stream"] = True

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        last_error: Exception | None = None
        response: httpx.Response | None = None
        max_attempts = self._max_retries + 1
        for attempt in range(1, max_attempts + 1):
            try:
                with httpx.Client(timeout=self._timeout) as client:
                    if self._stream_enabled:
                        try:
                            return self._run_turn_stream(client, headers, payload)
                        except (httpx.TransportError, ValueError) as exc:
                            last_error = exc
                            # Fallback to non-streaming in the same attempt.
                            payload["stream"] = False
                            response = client.post(
                                f"{self._base_url}/chat/completions",
                                headers=headers,
                                json=payload,
                            )
                    else:
                        response = client.post(
                            f"{self._base_url}/chat/completions",
                            headers=headers,
                            json=payload,
                        )
                break
            except httpx.TransportError as e:
                last_error = e
                if attempt < max_attempts and self._retry_backoff_seconds > 0:
                    time.sleep(self._retry_backoff_seconds * (2 ** (attempt - 1)))
                continue
        if response is None:
            raise ProviderError(
                f"Network error calling LLM API (attempt {max_attempts}/{max_attempts}): {last_error}"
            ) from last_error

        if response.status_code != 200:
            raise ProviderError(
                f"LLM API returned {response.status_code}: {response.text[:500]}"
            )

        return self._to_model_turn_result(response.json())

    def _run_turn_stream(
        self,
        client: httpx.Client,
        headers: dict[str, str],
        payload: dict[str, Any],
    ) -> ModelTurnResult:
        chunks: list[dict[str, Any]] = []
        with client.stream(
            "POST",
            f"{self._base_url}/chat/completions",
            headers=headers,
            json=payload,
        ) as response:
            if response.status_code != 200:
                raise ProviderError(
                    f"LLM API returned {response.status_code}: {response.text[:500]}"
                )
            for line in response.iter_lines():
                if not line:
                    continue
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid SSE chunk: {data[:120]}") from exc
                if isinstance(chunk, dict):
                    chunks.append(chunk)

        if not chunks:
            raise ValueError("Empty SSE response")
        merged = self._merge_stream_chunks(chunks)
        return self._to_model_turn_result(merged)

    def _merge_stream_chunks(self, chunks: list[dict[str, Any]]) -> dict[str, Any]:
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        finish_reason: str | None = None
        tool_calls: dict[int, dict[str, Any]] = {}

        for chunk in chunks:
            choices = chunk.get("choices", [])
            if not choices:
                continue
            choice = choices[0]
            delta = choice.get("delta", {})
            if not isinstance(delta, dict):
                delta = {}
            if isinstance(delta.get("content"), str):
                content_parts.append(delta["content"])
            if isinstance(delta.get("reasoning_content"), str):
                reasoning_parts.append(delta["reasoning_content"])
            finish = choice.get("finish_reason")
            if isinstance(finish, str) and finish:
                finish_reason = finish

            chunk_tool_calls = delta.get("tool_calls")
            if not isinstance(chunk_tool_calls, list):
                continue
            for item in chunk_tool_calls:
                if not isinstance(item, dict):
                    continue
                idx = item.get("index", 0)
                if not isinstance(idx, int):
                    continue
                current = tool_calls.setdefault(
                    idx,
                    {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                )
                if isinstance(item.get("id"), str):
                    current["id"] = item["id"]
                function = item.get("function", {})
                if isinstance(function, dict):
                    if isinstance(function.get("name"), str):
                        current["function"]["name"] = function["name"]
                    if isinstance(function.get("arguments"), str):
                        current["function"]["arguments"] += function["arguments"]

        sorted_calls = [tool_calls[idx] for idx in sorted(tool_calls)]
        return {
            "choices": [
                {
                    "message": {
                        "content": "".join(content_parts),
                        "reasoning_content": "".join(reasoning_parts) or None,
                        "tool_calls": sorted_calls or None,
                    },
                    "finish_reason": finish_reason or "stop",
                }
            ]
        }

    def _to_model_turn_result(self, data: dict[str, Any]) -> ModelTurnResult:
        choice = data.get("choices", [{}])[0]
        message = choice.get("message", {})

        # Parse tool calls if present.
        tool_calls: list[ToolCall] = []
        stop_reason = "completed"

        raw_tool_calls = message.get("tool_calls")
        if isinstance(raw_tool_calls, list):
            stop_reason = "tool_call"
            for tc in raw_tool_calls:
                tc_id = tc.get("id", "")
                tc_name = tc.get("function", {}).get("name", "")
                tc_args = tc.get("function", {}).get("arguments", "{}")
                try:
                    args = json.loads(tc_args) if isinstance(tc_args, str) else tc_args
                except json.JSONDecodeError:
                    args = {}
                tool_calls.append(
                    ToolCall(call_id=tc_id, tool_name=tc_name, arguments=args)
                )

        finish_reason = choice.get("finish_reason", "")
        if finish_reason == "stop":
            stop_reason = "completed"
        elif finish_reason == "tool_calls":
            stop_reason = "tool_call"
        elif finish_reason == "length":
            stop_reason = "completed"

        return ModelTurnResult(
            assistant_message=message.get("content"),
            tool_calls=tool_calls,
            reasoning_content=message.get("reasoning_content"),
            stop_reason=stop_reason,
        )

    @staticmethod
    def _message_to_dict(message: Message) -> dict[str, Any]:
        """Convert a Message to a dict for API serialization."""
        result: dict[str, Any] = {
            "role": message.role,
            "content": message.content,
        }
        if message.name:
            result["name"] = message.name
        if message.tool_call_id:
            result["tool_call_id"] = message.tool_call_id
        if message.tool_calls is not None:
            result["tool_calls"] = message.tool_calls
            # Kimi-compatible APIs require this field when "thinking" is enabled
            # and an assistant message contains tool_calls.
            result["reasoning_content"] = message.reasoning_content or ""
        elif message.reasoning_content is not None:
            result["reasoning_content"] = message.reasoning_content
        return result

    @property
    def timeout_seconds(self) -> float:
        return self._timeout_seconds

    @property
    def timeout(self) -> httpx.Timeout:
        return self._timeout

    @property
    def max_retries(self) -> int:
        return self._max_retries

    @property
    def stream_enabled(self) -> bool:
        return self._stream_enabled

    @property
    def retry_backoff_seconds(self) -> float:
        return self._retry_backoff_seconds

    @staticmethod
    def _parse_float(value: str, *, default: float) -> float:
        try:
            parsed = float(value)
            if parsed <= 0:
                return default
            return parsed
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _parse_int(value: str, *, default: int) -> int:
        try:
            parsed = int(value)
            if parsed < 0:
                return default
            return parsed
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _parse_bool(value: str, *, default: bool) -> bool:
        lowered = str(value).strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
        return default

    def _build_timeout(self, env: dict[str, str]) -> httpx.Timeout:
        connect = self._parse_float(env.get("timeout_connect_seconds", ""), default=self._timeout_seconds)
        read = self._parse_float(env.get("timeout_read_seconds", ""), default=self._timeout_seconds)
        write = self._parse_float(env.get("timeout_write_seconds", ""), default=self._timeout_seconds)
        pool = self._parse_float(env.get("timeout_pool_seconds", ""), default=self._timeout_seconds)
        return httpx.Timeout(connect=connect, read=read, write=write, pool=pool)
