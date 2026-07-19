"""In-memory SubjectRegistry implementation for deterministic routing tests."""

from __future__ import annotations

from dataclasses import dataclass, field

from discord_bot.domain.models import (
    GuildId,
    SubjectId,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.subject import SubjectRegistration


@dataclass
class InMemorySubjectRegistry(SubjectRegistry):
    """Maps subject registrations without external persistence."""

    registrations: dict[SubjectId, SubjectRegistration] = field(default_factory=dict)

    async def subject_for_guild(self, guild_id: GuildId) -> SubjectId | None:
        for registration in self.registrations.values():
            if registration.guild_id == guild_id:
                return registration.subject_id
        return None

    async def registration_for_subject(
        self,
        subject_id: SubjectId,
    ) -> SubjectRegistration | None:
        return self.registrations.get(subject_id)

    async def list_subject_registrations(self) -> tuple[SubjectRegistration, ...]:
        return tuple(
            sorted(
                self.registrations.values(),
                key=lambda registration: str(registration.subject_id),
            )
        )

    async def upsert_registration(self, registration: SubjectRegistration) -> None:
        """Create or update one complete subject registration."""
        self.registrations[registration.subject_id] = registration
