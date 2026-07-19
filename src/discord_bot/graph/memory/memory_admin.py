"""Checkpointer + Store backed StudentMemoryAdmin (/mi-historial, /borrar-historial).

`summary` stays session-aware — it applies the same 30-minute expiry the retired
`MemoryStore.load_stm` did, so an idle-but-unswept session reads as "no memory"
rather than showing a stale snapshot. `clear` wipes the student's own partition
only (STM thread + pointer + LTM), and the user-level DM binding only when it points
at this subject (isolation: clearing subject X must not unbind subject Y).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.dm_subject_binding import DmSubjectBinding
from discord_bot.domain.session_resolver import (
    DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    SessionReuse,
    reconcile_session_pointer,
    resolve_session,
)
from discord_bot.domain.turn import StmSnapshot
from discord_bot.graph.memory.session_memory import SessionMemory


class CheckpointerStudentMemoryAdmin:
    """Own-partition STM summary + full memory wipe over the checkpointer + Store."""

    def __init__(
        self,
        *,
        session_memory: SessionMemory,
        dm_binding: DmSubjectBinding,
        now: Callable[[], datetime] | None = None,
        timeout: timedelta = DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    ) -> None:
        self._session_memory = session_memory
        self._dm_binding = dm_binding
        self._now = now or (lambda: datetime.now(UTC))
        self._timeout = timeout

    async def summary(self, *, user_id: UserId, subject_id: SubjectId) -> StmSnapshot | None:
        pointer = await self._session_memory.get_pointer(user_id=user_id, subject_id=subject_id)
        if pointer is None:
            return None
        # Reconcile against the checkpoint before deciding expiry: persistence can
        # outpace the pointer mirror, so a raw pointer.last_turn_at may be stale and
        # wrongly read as expired. This matches the runner and the retention sweep.
        checkpoint_stm = await self._session_memory.read_stm(
            user_id=user_id, subject_id=subject_id, session_token=pointer.session_token
        )
        effective_pointer = reconcile_session_pointer(
            pointer=pointer, checkpoint_stm=checkpoint_stm
        )
        decision = resolve_session(
            session_token=effective_pointer.session_token if effective_pointer else None,
            last_turn_at=effective_pointer.last_turn_at if effective_pointer else None,
            now=self._now(),
            timeout=self._timeout,
        )
        if not isinstance(decision, SessionReuse):
            return None
        return checkpoint_stm

    async def clear(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        await self._session_memory.clear_session(user_id=user_id, subject_id=subject_id)
        if await self._dm_binding.bound_subject(user_id=user_id) == subject_id:
            await self._dm_binding.clear(user_id=user_id)
