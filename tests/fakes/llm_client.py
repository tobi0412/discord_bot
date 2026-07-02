"""In-memory LLMClient fake for tests."""

from __future__ import annotations

from collections.abc import Callable

from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionResult,
    LlmCompletionSuccess,
    LlmCompletionUnavailable,
)


class FakeLLMClient(LLMClient):
    """Returns scripted completions or signals unavailable."""

    def __init__(
        self,
        *,
        responses: dict[str, str] | None = None,
        default_response: str | None = None,
        unavailable: bool = False,
        handler: Callable[[LlmCompletionRequest], LlmCompletionResult] | None = None,
    ) -> None:
        self._responses = responses or {}
        self._default_response = default_response
        self._unavailable = unavailable
        self._handler = handler

    def complete(self, request: LlmCompletionRequest) -> LlmCompletionResult:
        if self._unavailable:
            return LlmCompletionUnavailable()
        if self._handler is not None:
            return self._handler(request)
        if request.prompt in self._responses:
            return LlmCompletionSuccess(content=self._responses[request.prompt])
        if self._default_response is not None:
            return LlmCompletionSuccess(content=self._default_response)
        return LlmCompletionUnavailable()
