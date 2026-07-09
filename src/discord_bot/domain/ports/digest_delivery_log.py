"""Digest delivery log port — weekly digest dedup that survives restarts."""

from __future__ import annotations

from datetime import date
from typing import Protocol

from discord_bot.domain.models import SubjectId


class DigestDeliveryLog(Protocol):
    """Record which subjects already received their digest for a slot date."""

    async def was_sent(self, *, subject_id: SubjectId, on_date: date) -> bool:
        """Return whether the digest was already delivered for that date."""

    async def record_sent(self, *, subject_id: SubjectId, on_date: date) -> None:
        """Persist one successful digest delivery."""
