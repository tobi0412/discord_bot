"""DM disambiguation store port — pre-subject routing state."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import UserId
from discord_bot.domain.turn import DmDisambiguationPending


class DmDisambiguationStore(Protocol):
    """Persist short-lived DM disambiguation prompts before a subject is resolved."""

    async def load_pending(self, *, user_id: UserId) -> DmDisambiguationPending | None:
        """Return a non-expired pending prompt, or None."""

    async def save_pending(self, pending: DmDisambiguationPending) -> None:
        """Create or replace a pending prompt for the user."""

    async def clear_pending(self, *, user_id: UserId) -> None:
        """Remove any pending prompt for the user."""
