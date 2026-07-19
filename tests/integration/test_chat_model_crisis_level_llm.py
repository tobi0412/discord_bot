"""Integration smoke tests for the ChatOpenAI-backed CrisisLevelLlm adapter."""

from __future__ import annotations

import os

import pytest
from langchain_openai import ChatOpenAI

from discord_bot.adapters.llm import ChatModelCrisisLevelLlm
from discord_bot.domain.models import CrisisLevel
from discord_bot.domain.ports.crisis_level_llm import CrisisLevelUnavailable


@pytest.mark.integration
@pytest.mark.skipif(
    os.environ.get("OPENAI_API_KEY") is None and os.environ.get("LITELLM_API_KEY") is None,
    reason="OPENAI_API_KEY / LITELLM_API_KEY not set",
)
async def test_chat_model_crisis_level_llm_live_classify() -> None:
    model_alias = os.environ.get("LITELLM_MODEL_DEFAULT", "openai/gpt-4o-mini")
    base_url = os.environ.get("LITELLM_BASE_URL") or None
    api_key = os.environ.get("LITELLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    client = ChatModelCrisisLevelLlm(
        ChatOpenAI(model=model_alias, base_url=base_url, api_key=api_key),
    )

    result = await client.classify(
        message="¿Cuándo es el parcial de algoritmos?",
        system=(
            "Classify student safety risk. Choose level one of: "
            "none, distress, self_harm_ambiguous, self_harm_explicit, imminent_risk."
        ),
        logical_caller="safety.classification",
    )

    assert not isinstance(result, CrisisLevelUnavailable)
    assert isinstance(result, CrisisLevel)
