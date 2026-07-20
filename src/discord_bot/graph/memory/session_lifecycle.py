"""Session idle-expiry choreography — one seam for turn, admin, and retention sweep.

Owns get → reconcile → resolve → optional ``session_close``. Continuity seeding and
origin-visibility filtering stay in the turn wrapper. Pure timeout math stays in
``domain.session_resolver``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from discord_bot.domain.models import SubjectId, UserId
from discord_bot.domain.session_resolver import (
    DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    SessionDecision,
    SessionOpen,
    SessionPointer,
    reconcile_session_pointer,
    resolve_session,
)
from discord_bot.domain.turn import StmSnapshot
from discord_bot.graph.memory.session_memory import SessionMemory


@dataclass(frozen=True, slots=True)
class SessionView:
    """Effective session state after pointer/checkpoint reconcile + idle resolve."""

    decision: SessionDecision
    effective_pointer: SessionPointer | None
    checkpoint_stm: StmSnapshot | None


class SessionLifecycle:
    """Load effective pointer, decide reuse-vs-open, and close when expiry must apply."""

    def __init__(
        self,
        *,
        session_memory: SessionMemory,
        now: Callable[[], datetime] | None = None,
        timeout: timedelta = DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    ) -> None:
        self._session_memory = session_memory
        self._now = now or (lambda: datetime.now(UTC))
        self._timeout = timeout

    async def inspect(self, *, user_id: UserId, subject_id: SubjectId) -> SessionView:
        """Return the reconciled decision without closing."""
        pointer = await self._session_memory.get_pointer(user_id=user_id, subject_id=subject_id)
        checkpoint_stm = (
            await self._session_memory.read_stm(
                user_id=user_id,
                subject_id=subject_id,
                session_token=pointer.session_token,
            )
            if pointer is not None
            else None
        )
        effective_pointer = reconcile_session_pointer(
            pointer=pointer,
            checkpoint_stm=checkpoint_stm,
        )
        decision = resolve_session(
            session_token=effective_pointer.session_token if effective_pointer else None,
            last_turn_at=effective_pointer.last_turn_at if effective_pointer else None,
            now=self._now(),
            timeout=self._timeout,
        )
        return SessionView(
            decision=decision,
            effective_pointer=effective_pointer,
            checkpoint_stm=checkpoint_stm,
        )

    async def close_if_expired(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        view: SessionView | None = None,
    ) -> bool:
        """Close when the session is open *and* an effective pointer exists.

        Pass a preloaded ``view`` to avoid a second inspect after the caller already
        loaded one. Returns ``True`` only when ``session_close`` ran.
        """
        resolved = (
            view if view is not None else await self.inspect(user_id=user_id, subject_id=subject_id)
        )
        if not isinstance(resolved.decision, SessionOpen):
            return False
        if resolved.effective_pointer is None:
            return False
        await self._session_memory.close_session(
            user_id=user_id,
            subject_id=subject_id,
            pointer=resolved.effective_pointer,
        )
        return True
