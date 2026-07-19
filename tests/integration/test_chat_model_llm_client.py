"""Integration smoke tests for the ChatOpenAI-backed LLMClient wrapper."""

from __future__ import annotations

import os

import pytest
from langchain_openai import ChatOpenAI

from discord_bot.adapters.llm import ChatModelLlmClient
from discord_bot.domain.ports.llm_client import (
    LlmCompletionRequest,
    LlmCompletionSuccess,
)


@pytest.mark.integration
@pytest.mark.skipif(
    os.environ.get("OPENAI_API_KEY") is None and os.environ.get("LITELLM_API_KEY") is None,
    reason="OPENAI_API_KEY / LITELLM_API_KEY not set",
)
async def test_chat_model_llm_client_live_completion() -> None:
    model_alias = os.environ.get("LITELLM_MODEL_DEFAULT", "openai/gpt-4o-mini")
    base_url = os.environ.get("LITELLM_BASE_URL") or None
    api_key = os.environ.get("LITELLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    client = ChatModelLlmClient(
        ChatOpenAI(model=model_alias, base_url=base_url, api_key=api_key),
    )

    result = await client.complete(
        LlmCompletionRequest(
            prompt="Reply with exactly: ok",
            system="You are a test assistant.",
        ),
    )

    assert isinstance(result, LlmCompletionSuccess)
    assert result.content
