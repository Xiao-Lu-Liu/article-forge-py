"""LLM provider base interface.

The abstraction supports multi-turn messages, tool-call intent signalling,
structured output, and stop-reason discrimination so that RunEngine can decide
what to do next without coupling to a specific provider.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass
class Message:
    """A single message in the LLM conversation."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    reasoning_content: str | None = None


@dataclass
class ToolCall:
    """A tool invocation requested by the model."""

    call_id: str
    tool_name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ModelTurnResult:
    """Result of a single LLM turn.

    Attributes:
        assistant_message: Text content returned by the model, if any.
        tool_calls: Tool invocations requested by the model.
        stop_reason: Why the turn ended.
    """

    assistant_message: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    reasoning_content: str | None = None
    stop_reason: Literal["completed", "tool_call", "needs_human", "error"] = "completed"


class LLMProvider:
    """Abstract adapter for LLM backends.

    Implementations must be stateless with respect to conversation history;
    the caller is responsible for threading the full messages list on each turn.
    """

    def run_turn(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]],
        model: str | None = None,
    ) -> ModelTurnResult:
        """Execute one model turn.

        Args:
            messages: Conversation history including system prompt.
            tools: JSONSchema-like tool definitions the model may call.
            model: Optional model identifier. When omitted, the provider uses
                its configured default model.

        Returns:
            ModelTurnResult describing what the model produced and why it stopped.

        Raises:
            ProviderError: on LLM API failure (translated by implementation).
        """
        raise NotImplementedError("Subclasses must implement run_turn")


class ProviderError(Exception):
    """Raised when an LLM provider call fails."""

    pass
