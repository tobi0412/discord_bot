"""In-memory subject registry for deterministic routing tests and bootstrap."""

from __future__ import annotations

from dataclasses import dataclass, field

from discord_bot.domain.models import GuildId, SubjectId, UserId


@dataclass
class SubjectRegistry:
    """Maps guilds to subjects and lists DM-eligible subjects per user."""

    guild_to_subject: dict[GuildId, SubjectId] = field(default_factory=dict)
    user_candidates: dict[UserId, list[SubjectId]] = field(default_factory=dict)

    def subject_for_guild(self, guild_id: GuildId) -> SubjectId | None:
        return self.guild_to_subject.get(guild_id)

    def eligible_subjects(self, user_id: UserId) -> list[SubjectId]:
        return list(self.user_candidates.get(user_id, []))
