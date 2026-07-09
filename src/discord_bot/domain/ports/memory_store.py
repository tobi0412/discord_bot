"""Memory store port — STM/LTM access partitioned by user_id + subject_id."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import StmSnapshot, SubjectId, UserId


class MemoryStore(Protocol):
    """Load and persist short-term session state for a student in one subject."""

    async def load_stm(self, *, user_id: UserId, subject_id: SubjectId) -> StmSnapshot | None:
        """Return the current STM snapshot, or None when no session exists."""

    async def save_stm(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        snapshot: StmSnapshot,
    ) -> None:
        """Persist STM for the given user and subject partition."""

    async def load_bound_subject_id(self, *, user_id: UserId) -> SubjectId | None:
        """Return the currently bound DM subject from open STM, if any."""

    async def clear_stm(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        """Delete the student's memory for one subject partition."""
