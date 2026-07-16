"""Unit tests for composition-root LLM wiring."""

from __future__ import annotations

from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.models import GuildId, GuildProvisioningBlocked
from discord_bot.main import (
    _GuildJoinHandler,
    build_live_discord_client,
    build_llm_client,
    build_outbound_dispatcher,
    build_trace_recorder,
    load_settings,
)
from discord_bot.settings import AppSettings
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher
from tests.fakes.subject_registry import make_subject_registry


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
        _settings(),
    )

    assert client.__class__.__name__ == "LiteLLMClient"


def test_build_llm_client_wraps_with_observability_when_enabled() -> None:
    client = build_llm_client(
        AppSettings(
            discord_token="discord-token",
            database_url="sqlite:///:memory:",
            litellm_model_default="openai/gpt-4o-mini",
            observability_enabled=True,
        )
    )

    assert client.__class__.__name__ == "ObservedLLMClient"


def test_build_trace_recorder_uses_noop_by_default() -> None:
    trace_recorder = build_trace_recorder(_settings())

    assert trace_recorder.__class__.__name__ == "NoopTraceRecorder"


def test_build_trace_recorder_uses_logging_when_enabled() -> None:
    trace_recorder = build_trace_recorder(
        AppSettings(
            discord_token="discord-token",
            database_url="sqlite:///:memory:",
            litellm_model_default="openai/gpt-4o-mini",
            observability_enabled=True,
        )
    )

    assert trace_recorder.__class__.__name__ == "LoggingTraceRecorder"


def test_build_trace_recorder_uses_jsonl_when_configured(tmp_path) -> None:
    trace_recorder = build_trace_recorder(
        AppSettings(
            discord_token="discord-token",
            database_url="sqlite:///:memory:",
            litellm_model_default="openai/gpt-4o-mini",
            observability_enabled=True,
            observability_recorder="jsonl",
            observability_trace_path=str(tmp_path / "agent-traces.jsonl"),
        )
    )

    assert trace_recorder.__class__.__name__ == "JsonlTraceRecorder"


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
    assert client.intents.message_content is True
    assert client.intents.members is True


async def test_guild_join_handler_dispatches_setup_note_when_provisioning_is_blocked() -> None:
    dispatcher = FakeOutboundDispatcher()
    handler = _GuildJoinHandler(
        provisioning_service=FakeSubjectProvisioningService(
            GuildProvisioningBlocked(
                guild_id=GuildId("123"),
                reason="missing_permissions",
                setup_channel_id="10",
                body="faltan permisos",
            )
        ),
        outbound_dispatcher=dispatcher,
    )

    await handler("123")

    assert len(dispatcher.publishes) == 1
    publish = dispatcher.publishes[0]
    assert publish.body == "faltan permisos"
    assert publish.publish_target.channel_id == "10"
    assert publish.subject_id is None


def _settings() -> AppSettings:
    return AppSettings(
        discord_token="discord-token",
        database_url="sqlite:///:memory:",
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


class FakeSubjectProvisioningService:
    def __init__(self, result: object) -> None:
        self._result = result

    async def provision_guild(self, *, guild_id: GuildId) -> object:
        del guild_id
        return self._result
