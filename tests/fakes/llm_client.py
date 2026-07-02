"""In-memory LLMClient fake for tests."""

from __future__ import annotations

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
    ) -> None:
        self._responses = responses or {}
        self._default_response = default_response
        self._unavailable = unavailable

    async def complete(self, request: LlmCompletionRequest) -> LlmCompletionResult:
        if self._unavailable:
            return LlmCompletionUnavailable()
        if request.prompt in self._responses:
            return LlmCompletionSuccess(content=self._responses[request.prompt])
        if self._default_response is not None:
            return LlmCompletionSuccess(content=self._default_response)
        return LlmCompletionUnavailable()
