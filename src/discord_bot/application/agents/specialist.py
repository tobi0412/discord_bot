"""Application-only contract for specialist agents."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from discord_bot.domain.models import (
    ActiveSpecialist,
    AssistanceMode,
    SpecialistReply,
    SubjectId,
)


class SpecialistAgent(Protocol):
    """Execute one specialist sub-task inside the application layer."""

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
    ) -> SpecialistReply:
        """Return one specialist reply shaped by the turn's assistance mode."""


SpecialistRegistry = Mapping[ActiveSpecialist, SpecialistAgent]


def specialist_unavailable_reply() -> SpecialistReply:
    """Safe fallback when a routed specialist is not registered."""
    return SpecialistReply(
        body=(
            "No puedo atender esa parte de la consulta en este momento. "
            "Consultá a tu docente o intentá reformularla."
        ),
        handoff_required=False,
    )
