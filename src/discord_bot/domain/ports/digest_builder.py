"""Feedback digest builder port for scheduled and on-demand delivery."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from discord_bot.domain.models import SubjectId
from discord_bot.domain.ports.outbound_dispatcher import OutboundEmbed


@dataclass(frozen=True, slots=True)
class DigestPayload:
    """Teacher-facing digest body plus optional rich embed."""

    body: str
    embed: OutboundEmbed


class DigestBuilder(Protocol):
    """Build the anonymized teacher digest for one subject."""

    async def build(self, *, subject_id: SubjectId) -> DigestPayload:
        """Return the teacher-facing digest body and embed."""
