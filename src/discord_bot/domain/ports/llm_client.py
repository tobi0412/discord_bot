"""LLM client port — model completions behind an adapter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class LlmCompletionRequest:
    """Prompt payload for a single completion call."""

    prompt: str
    system: str | None = None
    logical_caller: str | None = None


@dataclass(frozen=True, slots=True)
class LlmCompletionSuccess:
    """Model returned text content."""

    content: str


@dataclass(frozen=True, slots=True)
class LlmCompletionUnavailable:
    """Model call could not complete."""


LlmCompletionResult = LlmCompletionSuccess | LlmCompletionUnavailable


class LLMClient(Protocol):
    """Complete prompts for agents and safety classification."""

    async def complete(self, request: LlmCompletionRequest) -> LlmCompletionResult:
        """Return completion text or unavailable."""
