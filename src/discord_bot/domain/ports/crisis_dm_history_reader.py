"""Crisis DM history reader port."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.crisis import CrisisDmHistoryFetchResult
from discord_bot.domain.models import (
    SubjectId,
    UserId,
)


class CrisisDmHistoryReader(Protocol):
    """Fetch bot-student DM history on demand for crisis-purpose review."""

    async def fetch_dm_history(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> CrisisDmHistoryFetchResult:
        """Fetch the student's Discord DM history with the bot for this crisis request."""
