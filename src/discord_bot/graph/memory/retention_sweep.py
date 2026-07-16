"""Global scheduled close of expired student sessions."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from discord_bot.domain.session_resolver import (
    DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    SessionOpen,
    reconcile_session_pointer,
    resolve_session,
)
from discord_bot.graph.memory.session_memory import (
    SessionMemory,
    SessionPointerRef,
)

logger = logging.getLogger(__name__)


class SessionRetentionSweep:
    """Close expired session pointers that the lazy pre-turn path never revisits."""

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

    async def run_sweep(self) -> int:
        """Return the number of expired sessions closed in this sweep."""
        closed = 0
        now = self._now()
        for pointer_ref in await self._session_memory.list_pointer_refs():
            try:
                closed += await self._close_if_expired(pointer_ref=pointer_ref, now=now)
            except Exception:
                logger.exception(
                    "retention sweep item failed",
                    extra={
                        "user_id": str(pointer_ref.user_id),
                        "subject_id": str(pointer_ref.subject_id),
                    },
                )
        return closed

    async def _close_if_expired(
        self,
        *,
        pointer_ref: SessionPointerRef,
        now: datetime,
    ) -> int:
        pointer = await self._session_memory.get_pointer(
            user_id=pointer_ref.user_id,
            subject_id=pointer_ref.subject_id,
        )
        if pointer is None:
            return 0
        checkpoint_stm = await self._session_memory.read_stm(
            user_id=pointer_ref.user_id,
            subject_id=pointer_ref.subject_id,
            session_token=pointer.session_token,
        )
        effective_pointer = reconcile_session_pointer(
            pointer=pointer,
            checkpoint_stm=checkpoint_stm,
        )
        if effective_pointer is None:
            return 0
        decision = resolve_session(
            session_token=effective_pointer.session_token,
            last_turn_at=effective_pointer.last_turn_at,
            now=now,
            timeout=self._timeout,
        )
        if not isinstance(decision, SessionOpen):
            return 0
        await self._session_memory.close_session(
            user_id=pointer_ref.user_id,
            subject_id=pointer_ref.subject_id,
            pointer=effective_pointer,
        )
        return 1
