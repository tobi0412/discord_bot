"""Test helpers for SubjectRegistry construction."""

from __future__ import annotations

from discord_bot.domain.models import GuildId, SubjectId, UserId
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry


def make_subject_registry(
    *,
    guild_to_subject: dict[GuildId, SubjectId] | None = None,
    user_candidates: dict[UserId, list[SubjectId]] | None = None,
) -> InMemorySubjectRegistry:
    return InMemorySubjectRegistry(
        guild_to_subject=guild_to_subject or {},
        user_candidates=user_candidates or {},
    )
