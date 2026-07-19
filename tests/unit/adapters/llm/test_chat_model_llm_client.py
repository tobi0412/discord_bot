"""Unit tests for adapter ChatModel LLMClient wrapper."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from discord_bot.adapters.llm import ChatModelLlmClient
from discord_bot.domain.ports.llm_client import (
    LlmCompletionRequest,
    LlmCompletionSuccess,
    LlmCompletionUnavailable,
)


@pytest.mark.asyncio
async def test_complete_returns_success_for_model_content() -> None:
    ainvoke = AsyncMock(return_value=SimpleNamespace(content='{"level": "none"}'))
    client = ChatModelLlmClient(SimpleNamespace(ainvoke=ainvoke))  # type: ignore[arg-type]

    result = await client.complete(
        LlmCompletionRequest(prompt="hola", system="Classify safety."),
    )

    assert isinstance(result, LlmCompletionSuccess)
    assert result.content == '{"level": "none"}'
    ainvoke.assert_awaited_once_with(
        [("system", "Classify safety."), ("human", "hola")],
    )


@pytest.mark.asyncio
async def test_complete_omits_system_message_when_not_provided() -> None:
    ainvoke = AsyncMock(return_value=SimpleNamespace(content="ok"))
    client = ChatModelLlmClient(SimpleNamespace(ainvoke=ainvoke))  # type: ignore[arg-type]

    await client.complete(LlmCompletionRequest(prompt="hola"))

    ainvoke.assert_awaited_once_with([("human", "hola")])


@pytest.mark.asyncio
async def test_complete_returns_unavailable_on_timeout() -> None:
    async def slow_ainvoke(*_args: object, **_kwargs: object) -> SimpleNamespace:
        await asyncio.sleep(1)
        return SimpleNamespace(content="late")

    client = ChatModelLlmClient(
        SimpleNamespace(ainvoke=slow_ainvoke),  # type: ignore[arg-type]
        timeout_seconds=0.05,
    )

    result = await client.complete(LlmCompletionRequest(prompt="hola"))

    assert isinstance(result, LlmCompletionUnavailable)


@pytest.mark.asyncio
async def test_complete_returns_unavailable_on_provider_error() -> None:
    ainvoke = AsyncMock(side_effect=RuntimeError("provider down"))
    client = ChatModelLlmClient(SimpleNamespace(ainvoke=ainvoke))  # type: ignore[arg-type]

    result = await client.complete(LlmCompletionRequest(prompt="hola"))

    assert isinstance(result, LlmCompletionUnavailable)


@pytest.mark.asyncio
@pytest.mark.parametrize("content", ["", "   ", None])
async def test_complete_returns_unavailable_for_blank_content(content: str | None) -> None:
    ainvoke = AsyncMock(return_value=SimpleNamespace(content=content))
    client = ChatModelLlmClient(SimpleNamespace(ainvoke=ainvoke))  # type: ignore[arg-type]

    result = await client.complete(LlmCompletionRequest(prompt="hola"))

    assert isinstance(result, LlmCompletionUnavailable)
