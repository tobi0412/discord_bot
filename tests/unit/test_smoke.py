"""Smoke tests for package layout."""

from __future__ import annotations

import pytest

import discord_bot
from discord_bot.main import main, run


def test_package_imports() -> None:
    assert discord_bot.__version__ == "0.1.0"


def test_main_returns_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LITELLM_MODEL_DEFAULT", "openai/gpt-4o-mini")
    assert run() == 0


def test_main_prints_skeleton_message(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("LITELLM_MODEL_DEFAULT", "openai/gpt-4o-mini")
    main()
    captured = capsys.readouterr()
    assert "discord-bot skeleton ready" in captured.out
    assert "LiteLLMClient" in captured.out
