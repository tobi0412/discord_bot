"""LiteLLM-backed LLMClient adapter."""

from __future__ import annotations

import asyncio
from typing import Any

import litellm

from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionResult,
    LlmCompletionSuccess,
    LlmCompletionUnavailable,
)


class LiteLLMClient(LLMClient):
    """Complete prompts via LiteLLM with a bounded timeout and contained errors."""

    def __init__(self, *, model_alias: str, timeout_seconds: float = 30) -> None:
        self._model_alias = model_alias
        self._timeout_seconds = timeout_seconds

    async def complete(self, request: LlmCompletionRequest) -> LlmCompletionResult:
        messages: list[dict[str, str]] = []
        if request.system is not None:
            messages.append({"role": "system", "content": request.system})
        messages.append({"role": "user", "content": request.prompt})

        try:
            response = await asyncio.wait_for(
                litellm.acompletion(model=self._model_alias, messages=messages),
                timeout=self._timeout_seconds,
            )
        except Exception:
            return LlmCompletionUnavailable()

        content = _extract_content(response)
        if content is None:
            return LlmCompletionUnavailable()
        return LlmCompletionSuccess(content=content)


def _extract_content(response: Any) -> str | None:
    choices = getattr(response, "choices", None) or []
    if not choices:
        return None
    content = getattr(getattr(choices[0], "message", None), "content", None)
    if not isinstance(content, str):
        return None
    return content.strip() or None
