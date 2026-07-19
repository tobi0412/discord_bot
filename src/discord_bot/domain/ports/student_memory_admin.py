"""Student memory admin port — own-partition summary and wipe (/mi-historial, /borrar-historial)."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.turn import StmSnapshot


class StudentMemoryAdmin(Protocol):
    """Read and clear one student's memory for one subject (own partition only)."""

    async def summary(self, *, user_id: UserId, subject_id: SubjectId) -> StmSnapshot | None:
        """Return the active session's STM snapshot, or None when none is active."""

    async def clear(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        """Delete the student's memory for one subject (STM thread + LTM + DM binding)."""
