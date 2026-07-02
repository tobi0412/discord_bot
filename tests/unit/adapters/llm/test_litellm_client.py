"""Unit tests for the LiteLLM-backed LLMClient adapter."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from discord_bot.adapters.llm.litellm_client import LiteLLMClient
from discord_bot.domain.ports.llm_client import (
    LlmCompletionRequest,
    LlmCompletionSuccess,
    LlmCompletionUnavailable,
)

_MODEL = "openai/gpt-4o-mini"
_MODULE = "discord_bot.adapters.llm.litellm_client.litellm.acompletion"


def _response(*, content: str | None) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
    )


@pytest.mark.asyncio
async def test_complete_returns_success_for_model_content() -> None:
    client = LiteLLMClient(model_alias=_MODEL)
    with patch(_MODULE, new_callable=AsyncMock) as mock_completion:
        mock_completion.return_value = _response(content='{"level": "none"}')

        result = await client.complete(
            LlmCompletionRequest(prompt="hola", system="Classify safety."),
        )

    assert isinstance(result, LlmCompletionSuccess)
    assert result.content == '{"level": "none"}'
    mock_completion.assert_awaited_once_with(
        model=_MODEL,
        messages=[
            {"role": "system", "content": "Classify safety."},
            {"role": "user", "content": "hola"},
        ],
    )


@pytest.mark.asyncio
async def test_complete_omits_system_message_when_not_provided() -> None:
    client = LiteLLMClient(model_alias=_MODEL)
    with patch(_MODULE, new_callable=AsyncMock) as mock_completion:
        mock_completion.return_value = _response(content="ok")

        await client.complete(LlmCompletionRequest(prompt="hola"))

    mock_completion.assert_awaited_once_with(
        model=_MODEL,
        messages=[{"role": "user", "content": "hola"}],
    )


@pytest.mark.asyncio
async def test_complete_returns_unavailable_on_timeout() -> None:
    client = LiteLLMClient(model_alias=_MODEL, timeout_seconds=0.05)

    async def slow_completion(**_kwargs: object) -> SimpleNamespace:
        await asyncio.sleep(1)
        return _response(content="late")

    with patch(_MODULE, side_effect=slow_completion):
        result = await client.complete(LlmCompletionRequest(prompt="hola"))

    assert isinstance(result, LlmCompletionUnavailable)


@pytest.mark.asyncio
async def test_complete_returns_unavailable_on_provider_error() -> None:
    client = LiteLLMClient(model_alias=_MODEL)
    with patch(_MODULE, new_callable=AsyncMock) as mock_completion:
        mock_completion.side_effect = RuntimeError("provider down")

        result = await client.complete(LlmCompletionRequest(prompt="hola"))

    assert isinstance(result, LlmCompletionUnavailable)


@pytest.mark.asyncio
@pytest.mark.parametrize("content", ["", "   ", None])
async def test_complete_returns_unavailable_for_blank_content(content: str | None) -> None:
    client = LiteLLMClient(model_alias=_MODEL)
    with patch(_MODULE, new_callable=AsyncMock) as mock_completion:
        mock_completion.return_value = _response(content=content)

        result = await client.complete(LlmCompletionRequest(prompt="hola"))

    assert isinstance(result, LlmCompletionUnavailable)


@pytest.mark.asyncio
async def test_complete_returns_unavailable_when_choices_missing() -> None:
    client = LiteLLMClient(model_alias=_MODEL)
    with patch(_MODULE, new_callable=AsyncMock) as mock_completion:
        mock_completion.return_value = SimpleNamespace(choices=[])

        result = await client.complete(LlmCompletionRequest(prompt="hola"))

    assert isinstance(result, LlmCompletionUnavailable)
