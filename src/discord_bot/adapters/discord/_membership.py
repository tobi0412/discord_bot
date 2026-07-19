"""Shared Discord membership helpers for role and surface resolution."""

from __future__ import annotations

from collections.abc import Sequence

from discord_bot.domain.models import (
    DiscordSurface,
    ParticipantRole,
)
from discord_bot.domain.subject import SubjectRegistration


def participant_role(
    *,
    role_ids: Sequence[str],
    registration: SubjectRegistration,
) -> ParticipantRole:
    """Map Discord role IDs against a subject's registered roles."""
    normalized = {str(role_id) for role_id in role_ids}
    if str(registration.teacher_role_id) in normalized:
        return ParticipantRole.TEACHER
    if str(registration.assistant_role_id) in normalized:
        return ParticipantRole.ASSISTANT
    if str(registration.student_role_id) in normalized:
        return ParticipantRole.STUDENT
    return ParticipantRole.UNKNOWN


def surface_for_channel(
    *,
    channel_id: str,
    registration: SubjectRegistration,
) -> DiscordSurface | None:
    """Return the registered Discord surface for a channel, if any."""
    mapping = {
        str(registration.student_public_channel_id): DiscordSurface.STUDENT_PUBLIC,
        str(registration.teacher_material_channel_id): DiscordSurface.TEACHER_MATERIAL,
        str(registration.teacher_digest_channel_id): DiscordSurface.TEACHER_DIGEST,
        str(registration.teacher_crisis_channel_id): DiscordSurface.TEACHER_CRISIS,
    }
    return mapping.get(str(channel_id))
