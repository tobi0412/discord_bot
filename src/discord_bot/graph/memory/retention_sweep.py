"""Global scheduled close of expired student sessions and A6 drafts."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from discord_bot.domain.session_resolver import (
    DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    SessionOpen,
    reconcile_session_pointer,
    resolve_session,
)
from discord_bot.graph.agents.a6_curator import DRAFT_TTL
from discord_bot.graph.memory.a6_draft_index import A6DraftIndex, a6_confirmation_thread_id
from discord_bot.graph.memory.session_memory import (
    SessionMemory,
    SessionPointerRef,
)

logger = logging.getLogger(__name__)


class RetentionSweep:
    """Close expired session pointers and silently remove expired A6 drafts."""

    def __init__(
        self,
        *,
        session_memory: SessionMemory,
        a6_draft_index: A6DraftIndex | None = None,
        saver: BaseCheckpointSaver[Any] | None = None,
        now: Callable[[], datetime] | None = None,
        timeout: timedelta = DEFAULT_SESSION_INACTIVITY_TIMEOUT,
        a6_draft_ttl: timedelta = DRAFT_TTL,
    ) -> None:
        self._session_memory = session_memory
        self._a6_draft_index = a6_draft_index
        self._saver = saver
        self._now = now or (lambda: datetime.now(UTC))
        self._timeout = timeout
        self._a6_draft_ttl = a6_draft_ttl

    async def run_sweep(self) -> int:
        """Return expired sessions closed plus A6 drafts force-expired."""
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
        closed += await self._expire_a6_drafts(now=now)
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

    async def _expire_a6_drafts(self, *, now: datetime) -> int:
        if self._a6_draft_index is None or self._saver is None:
            return 0
        expired = 0
        for ref in await self._a6_draft_index.list_refs():
            try:
                if now - ref.created_at <= self._a6_draft_ttl:
                    continue
                await self._saver.adelete_thread(
                    a6_confirmation_thread_id(ref.subject_id, ref.draft_id)
                )
                await self._a6_draft_index.delete(
                    subject_id=ref.subject_id,
                    draft_id=ref.draft_id,
                )
                expired += 1
            except Exception:
                logger.exception(
                    "a6 draft retention sweep item failed",
                    extra={
                        "subject_id": str(ref.subject_id),
                        "draft_id": str(ref.draft_id),
                    },
                )
        return expired
