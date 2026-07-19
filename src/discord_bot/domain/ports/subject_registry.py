"""Subject registry port — bootstrap mappings for routing and authorization."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import (
    GuildId,
    SubjectId,
)
from discord_bot.domain.subject import SubjectRegistration


class SubjectRegistry(Protocol):
    """Read ops-owned subject registrations."""

    async def subject_for_guild(self, guild_id: GuildId) -> SubjectId | None:
        """Return the subject bound to a guild, or None when unmapped."""

    async def registration_for_subject(
        self,
        subject_id: SubjectId,
    ) -> SubjectRegistration | None:
        """Return the complete registration for a subject, or None when unmapped."""

    async def list_subject_registrations(self) -> tuple[SubjectRegistration, ...]:
        """Return all registered subjects."""


class SubjectRegistrationWriter(Protocol):
    """Persist complete subject registrations."""

    async def upsert_registration(self, registration: SubjectRegistration) -> None:
        """Create or update one complete subject registration."""
