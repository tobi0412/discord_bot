"""In-memory follow-up fakes for tests."""

from __future__ import annotations

from datetime import datetime

from discord_bot.domain.models import (
    FollowUpPreferences,
    SubjectId,
    UserId,
)


class FakeFollowUpStore:
    """Preference storage keyed by (user_id, subject_id); disabled by default."""

    def __init__(self) -> None:
        self._preferences: dict[tuple[UserId, SubjectId], FollowUpPreferences] = {}

    async def get_preferences(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> FollowUpPreferences:
        return self._preferences.get(
            (user_id, subject_id),
            FollowUpPreferences(
                user_id=user_id,
                subject_id=subject_id,
                follow_up_enabled=True,
                dm_contactable=False,
                last_contact_at=None,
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
        current = await self.get_preferences(user_id=user_id, subject_id=subject_id)
        self._preferences[(user_id, subject_id)] = FollowUpPreferences(
            user_id=user_id,
            subject_id=subject_id,
            follow_up_enabled=enabled,
            dm_contactable=dm_contactable,
            last_contact_at=current.last_contact_at,
        )

    async def record_contact(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        at: datetime,
    ) -> None:
        current = await self.get_preferences(user_id=user_id, subject_id=subject_id)
        self._preferences[(user_id, subject_id)] = FollowUpPreferences(
            user_id=user_id,
            subject_id=subject_id,
            follow_up_enabled=current.follow_up_enabled,
            dm_contactable=current.dm_contactable,
            last_contact_at=at,
        )

    async def reset_preferences(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        self._preferences.pop((user_id, subject_id), None)

    async def list_contactable(self, *, subject_id: SubjectId) -> tuple[UserId, ...]:
        return tuple(
            user_id
            for (user_id, stored_subject), prefs in self._preferences.items()
            if stored_subject == subject_id and prefs.follow_up_enabled and prefs.dm_contactable
        )
