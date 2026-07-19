"""SQLAlchemy implementation of FollowUpStore."""

from __future__ import annotations

import asyncio
from datetime import datetime

from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.models import FollowUpPreferencesRow
from discord_bot.adapters.persistence.session_locks import session_lock
from discord_bot.domain.models import (
    FollowUpPreferences,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.follow_up_store import FollowUpStore


class SqlAlchemyFollowUpStore(FollowUpStore):
    """Persist follow-up opt-in state keyed by user_id + subject_id."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._lock = session_lock(session)

    async def get_preferences(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> FollowUpPreferences:
        async with self._lock:
            return await asyncio.to_thread(
                self._get_preferences_sync, user_id=user_id, subject_id=subject_id
            )

    def _get_preferences_sync(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> FollowUpPreferences:
        row = self._session.get(FollowUpPreferencesRow, (str(user_id), str(subject_id)))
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
            last_contact_at=(
                datetime.fromisoformat(row.last_contact_at)
                if row.last_contact_at is not None
                else None
            ),
        )

    async def set_follow_up(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        enabled: bool,
        dm_contactable: bool,
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._set_follow_up_sync,
                user_id=user_id,
                subject_id=subject_id,
                enabled=enabled,
                dm_contactable=dm_contactable,
            )

    def _set_follow_up_sync(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        enabled: bool,
        dm_contactable: bool,
    ) -> None:
        row = self._session.get(FollowUpPreferencesRow, (str(user_id), str(subject_id)))
        if row is None:
            row = FollowUpPreferencesRow(
                user_id=str(user_id),
                subject_id=str(subject_id),
                follow_up_enabled=enabled,
                dm_contactable=dm_contactable,
                last_contact_at=None,
            )
            self._session.add(row)
        else:
            row.follow_up_enabled = enabled
            row.dm_contactable = dm_contactable
        self._session.commit()

    async def record_contact(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        at: datetime,
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._record_contact_sync,
                user_id=user_id,
                subject_id=subject_id,
                at=at,
            )

    def _record_contact_sync(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        at: datetime,
    ) -> None:
        row = self._session.get(FollowUpPreferencesRow, (str(user_id), str(subject_id)))
        if row is None:
            row = FollowUpPreferencesRow(
                user_id=str(user_id),
                subject_id=str(subject_id),
                follow_up_enabled=True,
                dm_contactable=False,
                last_contact_at=at.isoformat(),
            )
            self._session.add(row)
        else:
            row.last_contact_at = at.isoformat()
        self._session.commit()

    async def reset_preferences(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._reset_preferences_sync, user_id=user_id, subject_id=subject_id
            )

    def _reset_preferences_sync(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        row = self._session.get(FollowUpPreferencesRow, (str(user_id), str(subject_id)))
        if row is not None:
            self._session.delete(row)
            self._session.commit()
