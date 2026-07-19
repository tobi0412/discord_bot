"""In-memory DmDisambiguationStore fake for tests."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from discord_bot.domain.models import UserId
from discord_bot.domain.ports.dm_disambiguation_store import DmDisambiguationStore
from discord_bot.domain.turn import DmDisambiguationPending


class FakeDmDisambiguationStore(DmDisambiguationStore):
    """Records short-lived pending DM subject choices."""

    def __init__(self, *, now: Callable[[], datetime] | None = None) -> None:
        self._now = now or (lambda: datetime.now(UTC))
        self._pending: dict[UserId, DmDisambiguationPending] = {}

    async def load_pending(self, *, user_id: UserId) -> DmDisambiguationPending | None:
        pending = self._pending.get(user_id)
        if pending is None:
            return None
        if pending.expires_at <= self._now():
            del self._pending[user_id]
            return None
        return pending

    async def save_pending(self, pending: DmDisambiguationPending) -> None:
        self._pending[pending.user_id] = pending

    async def clear_pending(self, *, user_id: UserId) -> None:
        self._pending.pop(user_id, None)
