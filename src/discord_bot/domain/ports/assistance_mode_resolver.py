"""Assistance mode resolver port — pre-generation strictness for specialists."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import (
    AssistanceMode,
    SubjectId,
)


class AssistanceModeResolver(Protocol):
    """Resolve the turn's assistance strictness before specialists draft."""

    async def resolve_assistance_mode(
        self,
        *,
        subject_id: SubjectId,
        inbound_message: str,
    ) -> AssistanceMode:
        """Return the strictest applicable mode; fail closed to the strictest."""
