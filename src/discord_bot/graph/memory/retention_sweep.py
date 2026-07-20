"""Global scheduled close of expired student sessions and A6 drafts."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from discord_bot.graph.agents.a6_curator import DRAFT_TTL
from discord_bot.graph.memory.a6_draft_index import A6DraftIndex, a6_confirmation_thread_id
from discord_bot.graph.memory.session_lifecycle import SessionLifecycle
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
        session_lifecycle: SessionLifecycle,
        a6_draft_index: A6DraftIndex | None = None,
        saver: BaseCheckpointSaver[Any] | None = None,
        now: Callable[[], datetime] | None = None,
        a6_draft_ttl: timedelta = DRAFT_TTL,
    ) -> None:
        self._session_memory = session_memory
        self._session_lifecycle = session_lifecycle
        self._a6_draft_index = a6_draft_index
        self._saver = saver
        self._now = now or (lambda: datetime.now(UTC))
        self._a6_draft_ttl = a6_draft_ttl

    async def run_sweep(self) -> int:
        """Return expired sessions closed plus A6 drafts force-expired."""
        closed = 0
        for pointer_ref in await self._session_memory.list_pointer_refs():
            try:
                closed += await self._close_if_expired(pointer_ref=pointer_ref)
            except Exception:
                logger.exception(
                    "retention sweep item failed",
                    extra={
                        "user_id": str(pointer_ref.user_id),
                        "subject_id": str(pointer_ref.subject_id),
                    },
                )
        closed += await self._expire_a6_drafts(now=self._now())
        return closed

    async def _close_if_expired(self, *, pointer_ref: SessionPointerRef) -> int:
        closed = await self._session_lifecycle.close_if_expired(
            user_id=pointer_ref.user_id,
            subject_id=pointer_ref.subject_id,
        )
        return 1 if closed else 0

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
