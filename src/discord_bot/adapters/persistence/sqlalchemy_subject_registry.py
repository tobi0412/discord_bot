"""SQLAlchemy implementation of SubjectRegistry."""

from __future__ import annotations

from sqlalchemy import select

from discord_bot.adapters.persistence.models import SubjectRegistrationRow
from discord_bot.adapters.persistence.session_scope import AsyncSessionFactory, session_scope
from discord_bot.adapters.persistence.subject_registration_mapping import (
    registration_to_row,
    row_to_registration,
)
from discord_bot.domain.models import (
    GuildId,
    SubjectId,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.subject import SubjectRegistration


class SqlAlchemySubjectRegistry(SubjectRegistry):
    """Read and seed subject registrations from the subject_registry table."""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def subject_for_guild(self, guild_id: GuildId) -> SubjectId | None:
        async with session_scope(self._session_factory) as session:
            row = await session.scalar(
                select(SubjectRegistrationRow).where(
                    SubjectRegistrationRow.guild_id == str(guild_id),
                )
            )
            if row is None:
                return None
            return SubjectId(row.subject_id)

    async def registration_for_subject(
        self,
        subject_id: SubjectId,
    ) -> SubjectRegistration | None:
        async with session_scope(self._session_factory) as session:
            row = await session.get(SubjectRegistrationRow, str(subject_id))
            if row is None:
                return None
            return row_to_registration(row)

    async def list_subject_registrations(self) -> tuple[SubjectRegistration, ...]:
        async with session_scope(self._session_factory) as session:
            result = await session.scalars(
                select(SubjectRegistrationRow).order_by(SubjectRegistrationRow.subject_id)
            )
            return tuple(row_to_registration(row) for row in result.all())

    async def upsert_registration(self, registration: SubjectRegistration) -> None:
        """Create or update one complete subject registration."""
        async with session_scope(self._session_factory) as session:
            await session.merge(registration_to_row(registration))
