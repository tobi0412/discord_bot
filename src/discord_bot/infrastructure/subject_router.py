"""Deterministic SubjectRouter implementation."""

from __future__ import annotations

from discord_bot.domain.models import (
    GuildId,
    NeedsDisambiguation,
    Resolved,
    SubjectResolution,
    UnknownGuild,
)
from discord_bot.domain.ports.subject_router import SubjectRouter, SubjectRouterRequest
from discord_bot.infrastructure.subject_registry import SubjectRegistry


class InMemorySubjectRouter(SubjectRouter):
    """Resolve subjects from an injected in-memory registry."""

    def __init__(self, registry: SubjectRegistry) -> None:
        self._registry = registry

    def resolve(self, request: SubjectRouterRequest) -> SubjectResolution:
        if request.guild_id is not None:
            return self._resolve_in_guild(request.guild_id)
        return self._resolve_dm(request)

    def _resolve_in_guild(self, guild_id: GuildId) -> SubjectResolution:
        subject_id = self._registry.subject_for_guild(guild_id)
        if subject_id is None:
            return UnknownGuild()
        return Resolved(subject_id=subject_id)

    def _resolve_dm(self, request: SubjectRouterRequest) -> SubjectResolution:
        eligible_subjects = sorted(self._registry.eligible_subjects(request.user_id), key=str)

        for new_subject_id in (request.switched_subject_id, request.bound_subject_id):
            if new_subject_id is not None and new_subject_id in eligible_subjects:
                return Resolved(subject_id=new_subject_id)

        if len(eligible_subjects) == 1:
            return Resolved(subject_id=eligible_subjects[0])

        return NeedsDisambiguation(eligible_subjects=tuple(eligible_subjects))
