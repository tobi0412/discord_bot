"""Checkpointer + Store backed StudentMemoryAdmin (/mi-historial, /borrar-historial).

`summary` stays session-aware — it applies the same 30-minute expiry the retired
`MemoryStore.load_stm` did, so an idle-but-unswept session reads as "no memory"
rather than showing a stale snapshot. `clear` wipes the student's own partition
only (STM thread + pointer + LTM), and the user-level DM binding only when it points
at this subject (isolation: clearing subject X must not unbind subject Y).
"""

from __future__ import annotations

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.dm_subject_binding import DmSubjectBinding
from discord_bot.domain.session_resolver import SessionReuse
from discord_bot.domain.turn import StmSnapshot
from discord_bot.graph.memory.session_lifecycle import SessionLifecycle
from discord_bot.graph.memory.session_memory import SessionMemory


class CheckpointerStudentMemoryAdmin:
    """Own-partition STM summary + full memory wipe over the checkpointer + Store."""

    def __init__(
        self,
        *,
        session_memory: SessionMemory,
        session_lifecycle: SessionLifecycle,
        dm_binding: DmSubjectBinding,
    ) -> None:
        self._session_memory = session_memory
        self._session_lifecycle = session_lifecycle
        self._dm_binding = dm_binding

    async def summary(self, *, user_id: UserId, subject_id: SubjectId) -> StmSnapshot | None:
        view = await self._session_lifecycle.inspect(user_id=user_id, subject_id=subject_id)
        if not isinstance(view.decision, SessionReuse):
            return None
        return view.checkpoint_stm

    async def clear(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        await self._session_memory.clear_session(user_id=user_id, subject_id=subject_id)
        if await self._dm_binding.bound_subject(user_id=user_id) == subject_id:
            await self._dm_binding.clear(user_id=user_id)
