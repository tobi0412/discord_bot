"""Store-backed DM subject binding with lazy expiry (ADR-0004 §1 reconciliation).

The ADR specifies native Store TTL, but ``InMemoryStore`` does not support TTL
(``put(ttl=)`` raises), so the binding carries an explicit ``expires_at`` instead:
reads treat expired entries as absent (and delete them), and ``bind`` refreshes the
window. Preserves the retired open-STM scan's lazy 30-minute semantics.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from langgraph.store.base import BaseStore

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.session_resolver import DEFAULT_SESSION_INACTIVITY_TIMEOUT

_DM_BINDING_NS = "dm_binding"
_BINDING_KEY = "binding"


class StoreDmSubjectBinding:
    """Persist a student's explicit DM subject choice with lazy 30-min expiry."""

    def __init__(
        self,
        *,
        store: BaseStore,
        now: Callable[[], datetime] | None = None,
        ttl: timedelta = DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    ) -> None:
        self._store = store
        self._now = now or (lambda: datetime.now(UTC))
        self._ttl = ttl

    async def bind(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        await self._store.aput(
            _ns(user_id),
            _BINDING_KEY,
            {
                "subject_id": str(subject_id),
                "expires_at": (self._now() + self._ttl).isoformat(),
            },
        )

    async def bound_subject(self, *, user_id: UserId) -> SubjectId | None:
        item = await self._store.aget(_ns(user_id), _BINDING_KEY)
        if item is None:
            return None
        if datetime.fromisoformat(item.value["expires_at"]) <= self._now():
            await self._store.adelete(_ns(user_id), _BINDING_KEY)
            return None
        return SubjectId(item.value["subject_id"])

    async def clear(self, *, user_id: UserId) -> None:
        await self._store.adelete(_ns(user_id), _BINDING_KEY)


def _ns(user_id: UserId) -> tuple[str, str]:
    return (_DM_BINDING_NS, str(user_id))
