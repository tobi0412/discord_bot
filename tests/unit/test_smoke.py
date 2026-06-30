"""Smoke tests for Phase 1 package layout."""

import pytest

import discord_bot
from discord_bot.main import main, run


def test_package_imports() -> None:
    assert discord_bot.__version__ == "0.1.0"


def test_main_returns_zero() -> None:
    assert run() == 0


def test_main_prints_skeleton_message(capsys: pytest.CaptureFixture[str]) -> None:
    main()
    captured = capsys.readouterr()
    assert "discord-bot skeleton ready" in captured.out
