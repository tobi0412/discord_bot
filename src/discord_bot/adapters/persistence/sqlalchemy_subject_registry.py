"""SQLAlchemy implementation of SubjectRegistry."""

from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.models import SubjectRegistrationRow
from discord_bot.adapters.persistence.subject_registration_mapping import (
    registration_to_row,
    row_to_registration,
)
from discord_bot.domain.models import GuildId, SubjectId, SubjectRegistration
from discord_bot.domain.ports.subject_registry import SubjectRegistry


class SqlAlchemySubjectRegistry(SubjectRegistry):
    """Read and seed subject registrations from the subject_registry table."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._lock = asyncio.Lock()

    async def subject_for_guild(self, guild_id: GuildId) -> SubjectId | None:
        async with self._lock:
            return await asyncio.to_thread(self._subject_for_guild_sync, guild_id)

    def _subject_for_guild_sync(self, guild_id: GuildId) -> SubjectId | None:
        row = self._session.scalar(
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
        async with self._lock:
            return await asyncio.to_thread(self._registration_for_subject_sync, subject_id)

    def _registration_for_subject_sync(
        self,
        subject_id: SubjectId,
    ) -> SubjectRegistration | None:
        row = self._session.get(SubjectRegistrationRow, str(subject_id))
        if row is None:
            return None
        return row_to_registration(row)

    async def list_subject_registrations(self) -> tuple[SubjectRegistration, ...]:
        async with self._lock:
            return await asyncio.to_thread(self._list_subject_registrations_sync)

    def _list_subject_registrations_sync(self) -> tuple[SubjectRegistration, ...]:
        rows = self._session.scalars(
            select(SubjectRegistrationRow).order_by(SubjectRegistrationRow.subject_id)
        ).all()
        return tuple(row_to_registration(row) for row in rows)

    async def upsert_registration(self, registration: SubjectRegistration) -> None:
        """Create or update one complete subject registration."""
        async with self._lock:
            await asyncio.to_thread(self._upsert_registration_sync, registration)

    def _upsert_registration_sync(self, registration: SubjectRegistration) -> None:
        self._session.merge(registration_to_row(registration))
        self._session.commit()


def subject_registry_from_session(session: Session) -> SubjectRegistry:
    """Return a SubjectRegistry backed by the given SQLAlchemy session."""
    return SqlAlchemySubjectRegistry(session)
