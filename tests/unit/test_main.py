"""Unit tests for composition-root LLM wiring."""

from __future__ import annotations

from pathlib import Path

import pytest

from discord_bot.main import build_llm_client
from discord_bot.settings import AppSettings


def test_build_llm_client_requires_model_alias(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("LITELLM_MODEL_DEFAULT", raising=False)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(RuntimeError, match="LITELLM_MODEL_DEFAULT"):
        build_llm_client()


def test_build_llm_client_uses_model_alias() -> None:
    client = build_llm_client(
        AppSettings(litellm_model_default="openai/gpt-4o-mini"),
    )

    assert client.__class__.__name__ == "LiteLLMClient"
