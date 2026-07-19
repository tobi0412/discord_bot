"""Specialist agent contract and registry consumed by the turn graph."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from discord_bot.domain.models import (
    AssistanceMode,
    SubjectId,
)
from discord_bot.domain.turn import (
    ActiveSpecialist,
    SpecialistReply,
    ValidatedCode,
)


class SpecialistAgent(Protocol):
    """Execute one specialist sub-task."""

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        """Return one specialist reply shaped by the turn's assistance mode."""


SpecialistRegistry = Mapping[ActiveSpecialist, SpecialistAgent]
