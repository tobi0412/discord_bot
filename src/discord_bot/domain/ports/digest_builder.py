"""Feedback digest builder port for scheduled and on-demand delivery."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import SubjectId


class DigestBuilder(Protocol):
    """Build the anonymized teacher digest for one subject."""

    async def build(self, *, subject_id: SubjectId) -> str:
        """Return the teacher-facing digest body."""
