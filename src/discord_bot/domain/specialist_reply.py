"""Fallback reply constructor when a routed specialist is unavailable."""

from __future__ import annotations

from discord_bot.domain.models import SpecialistReply


def specialist_unavailable_reply() -> SpecialistReply:
    """Safe fallback when a routed specialist is not registered."""
    return SpecialistReply(
        body=(
            "No puedo atender esa parte de la consulta en este momento. "
            "Consultá a tu docente o intentá reformularla."
        ),
        handoff_required=False,
    )
