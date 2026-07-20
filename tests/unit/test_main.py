"""Unit tests for composition-root LLM wiring."""

from __future__ import annotations

from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from discord_bot.main import (
    build_crisis_level_llm,
    build_live_discord_client,
    build_outbound_dispatcher,
    load_settings,
)
from discord_bot.settings import AppSettings
from tests.fakes.subject_registry import make_subject_registry


def test_build_crisis_level_llm_requires_model_alias(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("LITELLM_MODEL_DEFAULT", raising=False)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(RuntimeError, match="LITELLM_MODEL_DEFAULT"):
        build_crisis_level_llm()


def test_build_crisis_level_llm_uses_proxy_chat_model() -> None:
    client = build_crisis_level_llm(
        _settings(),
    )

    assert client.__class__.__name__ == "ChatModelCrisisLevelLlm"


def test_build_outbound_dispatcher_uses_discord_adapter() -> None:
    dispatcher = build_outbound_dispatcher(
        discord_client=_FakeDiscordClient(),
        subject_registry=make_subject_registry(),
    )

    assert dispatcher.__class__.__name__ == "RetryingOutboundDispatcher"


def test_load_settings_reports_missing_startup_configuration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("LITELLM_MODEL_DEFAULT", raising=False)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(RuntimeError, match="DATABASE_URL.*DISCORD_TOKEN.*LITELLM_MODEL_DEFAULT"):
        load_settings()


def test_build_live_discord_client_wires_public_mention_gateway() -> None:
    client = build_live_discord_client(_settings(), saver=InMemorySaver(), store=InMemoryStore())

    assert client.__class__.__name__ == "StudentMentionDiscordClient"
    assert client.gateway is not None
    assert client.guild_join_handler is not None
    assert client.guild_surface_sync_handler is not None
    assert client.intents.message_content is True
    assert client.intents.members is True


def _settings() -> AppSettings:
    return AppSettings(
        discord_token="discord-token",
        database_url="sqlite+aiosqlite:///:memory:",
        litellm_model_default="openai/gpt-4o-mini",
        litellm_base_url="https://litellm.example/v1",
        litellm_api_key="sk-proxy-test",
    )


class _FakeDiscordClient:
    def is_ready(self) -> bool:
        return True

    def get_channel(self, channel_id: int) -> object | None:
        return None

    async def fetch_channel(self, channel_id: int) -> object | None:
        return None

    def get_user(self, user_id: int) -> object | None:
        return None

    async def fetch_user(self, user_id: int) -> object | None:
        return None

    def get_interaction(self, interaction_id: int) -> object | None:
        return None
