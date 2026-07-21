"""SQLAlchemy implementation of FollowUpStore."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from discord_bot.adapters.persistence.models import FollowUpPreferencesRow
from discord_bot.adapters.persistence.session_scope import AsyncSessionFactory, session_scope
from discord_bot.domain.models import (
    FollowUpPreferences,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.follow_up_store import FollowUpStore


class SqlAlchemyFollowUpStore(FollowUpStore):
    """Persist follow-up opt-in state keyed by user_id + subject_id."""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def get_preferences(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> FollowUpPreferences:
        async with session_scope(self._session_factory) as session:
            row = await session.get(FollowUpPreferencesRow, (str(user_id), str(subject_id)))
            if row is None:
                return FollowUpPreferences(
                    user_id=user_id,
                    subject_id=subject_id,
                    follow_up_enabled=True,
                    dm_contactable=False,
                    last_contact_at=None,
                )
            return FollowUpPreferences(
                user_id=user_id,
                subject_id=subject_id,
                follow_up_enabled=row.follow_up_enabled,
                dm_contactable=row.dm_contactable,
                last_contact_at=row.last_contact_at,
            )

    async def set_follow_up(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        enabled: bool,
        dm_contactable: bool,
    ) -> None:
        async with session_scope(self._session_factory) as session:
            row = await session.get(FollowUpPreferencesRow, (str(user_id), str(subject_id)))
            if row is None:
                session.add(
                    FollowUpPreferencesRow(
                        user_id=str(user_id),
                        subject_id=str(subject_id),
                        follow_up_enabled=enabled,
                        dm_contactable=dm_contactable,
                        last_contact_at=None,
                    )
                )
            else:
                row.follow_up_enabled = enabled
                row.dm_contactable = dm_contactable

    async def record_contact(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        at: datetime,
    ) -> None:
        async with session_scope(self._session_factory) as session:
            row = await session.get(FollowUpPreferencesRow, (str(user_id), str(subject_id)))
            if row is None:
                session.add(
                    FollowUpPreferencesRow(
                        user_id=str(user_id),
                        subject_id=str(subject_id),
                        follow_up_enabled=True,
                        dm_contactable=False,
                        last_contact_at=at,
                    )
                )
            else:
                row.last_contact_at = at

    async def reset_preferences(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        async with session_scope(self._session_factory) as session:
            row = await session.get(FollowUpPreferencesRow, (str(user_id), str(subject_id)))
            if row is not None:
                await session.delete(row)

    async def list_contactable(self, *, subject_id: SubjectId) -> tuple[UserId, ...]:
        async with session_scope(self._session_factory) as session:
            result = await session.execute(
                select(FollowUpPreferencesRow.user_id).where(
                    FollowUpPreferencesRow.subject_id == str(subject_id),
                    FollowUpPreferencesRow.follow_up_enabled.is_(True),
                    FollowUpPreferencesRow.dm_contactable.is_(True),
                )
            )
            return tuple(UserId(user_id) for user_id in result.scalars().all())
