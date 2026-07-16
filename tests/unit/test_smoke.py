"""Smoke tests for package layout."""

from __future__ import annotations

import pytest

import discord_bot
import discord_bot.main as main_module


def test_package_imports() -> None:
    assert discord_bot.__version__ == "0.1.0"


def test_main_returns_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module, "main", lambda: None)

    assert main_module.run() == 0


def test_main_runs_live_client_with_configured_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeLiveClient()
    monkeypatch.setenv("DISCORD_TOKEN", "discord-token")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("LITELLM_MODEL_DEFAULT", "openai/gpt-4o-mini")
    monkeypatch.setattr(main_module, "build_checkpointer", lambda settings=None: _FakeAsyncCM())
    monkeypatch.setattr(main_module, "build_store", lambda settings=None: _FakeAsyncCM())
    monkeypatch.setattr(
        main_module,
        "build_live_discord_client",
        lambda settings, *, saver, store: client,
    )

    main_module.main()

    assert client.tokens == ["discord-token"]


class _FakeAsyncCM:
    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _FakeLiveClient:
    def __init__(self) -> None:
        self.tokens: list[str] = []

    async def __aenter__(self) -> _FakeLiveClient:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    async def start(self, token: str) -> None:
        self.tokens.append(token)
