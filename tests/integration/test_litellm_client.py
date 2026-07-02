"""Integration smoke tests for the LiteLLM-backed LLMClient adapter."""

from __future__ import annotations

import os

import pytest

from discord_bot.adapters.llm.litellm_client import LiteLLMClient
from discord_bot.domain.ports.llm_client import (
    LlmCompletionRequest,
    LlmCompletionSuccess,
)


@pytest.mark.integration
@pytest.mark.skipif(
    os.environ.get("OPENAI_API_KEY") is None,
    reason="OPENAI_API_KEY not set",
)
async def test_litellm_client_live_completion() -> None:
    model_alias = os.environ.get("LITELLM_MODEL_DEFAULT", "openai/gpt-4o-mini")
    client = LiteLLMClient(model_alias=model_alias)

    result = await client.complete(
        LlmCompletionRequest(
            prompt="Reply with exactly: ok",
            system="You are a test assistant.",
        ),
    )

    assert isinstance(result, LlmCompletionSuccess)
    assert result.content
