"""Resolve DM subject candidates from registry and Discord membership."""

from __future__ import annotations

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.discord_membership import DiscordMembershipReader
from discord_bot.domain.ports.dm_subject_candidate_resolver import DmSubjectCandidateResolver
from discord_bot.domain.ports.subject_registry import SubjectRegistry


class RegistryBackedDmSubjectCandidateResolver(DmSubjectCandidateResolver):
    """Filter registered subjects by current Discord student-role membership."""

    def __init__(
        self,
        *,
        subject_registry: SubjectRegistry,
        membership_reader: DiscordMembershipReader,
    ) -> None:
        self._subject_registry = subject_registry
        self._membership_reader = membership_reader

    async def eligible_subjects(self, user_id: UserId) -> tuple[SubjectId, ...]:
        eligible_subjects: list[SubjectId] = []
        for registration in await self._subject_registry.list_subject_registrations():
            if await self._membership_reader.has_role(
                user_id=user_id,
                guild_id=registration.guild_id,
                role_id=registration.student_role_id,
            ):
                eligible_subjects.append(registration.subject_id)
        return tuple(sorted(eligible_subjects, key=str))
