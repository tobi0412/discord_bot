"""Unit tests for Discord message splitting."""

from __future__ import annotations

from discord_bot.adapters.discord.discord_message_split import (
    DISCORD_MESSAGE_LIMIT,
    split_discord_content,
)


def test_short_content_is_not_split() -> None:
    assert split_discord_content("hola") == ("hola",)


def test_empty_content_returns_single_empty_chunk() -> None:
    assert split_discord_content("") == ("",)


def test_long_content_splits_on_paragraph_boundary() -> None:
    first = "a" * 1500
    second = "b" * 1500
    content = f"{first}\n\n{second}"

    chunks = split_discord_content(content)

    assert chunks == (first, second)
    assert all(len(chunk) <= DISCORD_MESSAGE_LIMIT for chunk in chunks)


def test_long_line_without_breaks_is_hard_split() -> None:
    content = "x" * 4500

    chunks = split_discord_content(content)

    assert len(chunks) == 3
    assert chunks[0] == "x" * DISCORD_MESSAGE_LIMIT
    assert chunks[1] == "x" * DISCORD_MESSAGE_LIMIT
    assert chunks[2] == "x" * 500
    assert "".join(chunks) == content
