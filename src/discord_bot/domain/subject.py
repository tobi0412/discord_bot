"""Subject registration, guild provisioning, and subject-resolution types."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
)


@dataclass(frozen=True, slots=True)
class SubjectRegistration:
    """Ops-owned Discord registration for one subject."""

    subject_id: SubjectId
    display_name: SubjectDisplayName
    guild_id: GuildId
    student_public_channel_id: DiscordChannelId
    teacher_material_channel_id: DiscordChannelId
    teacher_digest_channel_id: DiscordChannelId
    teacher_crisis_channel_id: DiscordChannelId
    student_role_id: DiscordRoleId
    teacher_role_id: DiscordRoleId
    assistant_role_id: DiscordRoleId
    course_timezone: str
    quiet_hours_start: time
    quiet_hours_end: time
    digest_day: int
    digest_hour: int


@dataclass(frozen=True, slots=True)
class GuildSubjectInfrastructure:
    """Discord guild resources discovered or created for subject onboarding."""

    guild_id: GuildId
    guild_name: str
    student_public_channel_id: DiscordChannelId
    teacher_material_channel_id: DiscordChannelId
    teacher_digest_channel_id: DiscordChannelId
    teacher_crisis_channel_id: DiscordChannelId
    student_role_id: DiscordRoleId
    teacher_role_id: DiscordRoleId
    assistant_role_id: DiscordRoleId


@dataclass(frozen=True, slots=True)
class GuildProvisioningBlocked:
    """Dynamic guild provisioning could not complete safely."""

    guild_id: GuildId
    reason: str
    setup_channel_id: DiscordChannelId | None = None
    body: str = (
        "No pude completar la configuración automática del servidor. "
        "Revisá que el bot tenga permisos para ver canales, crear canales y roles, "
        "o cargá la materia manualmente con el seed de subject_registry."
    )


GuildProvisioningResult = GuildSubjectInfrastructure | GuildProvisioningBlocked


@dataclass(frozen=True, slots=True)
class SubjectProvisioningCreated:
    """A subject registration was created from dynamic guild provisioning."""

    registration: SubjectRegistration


@dataclass(frozen=True, slots=True)
class SubjectProvisioningAlreadyExists:
    """The guild already had a persisted subject registration.

    ``resync_blocked_reason`` carries the gateway's blocked reason when the
    Discord surface re-sync could not complete (e.g. after a kick +
    re-invite orphaned the channel overwrites); ``None`` when healthy.
    """

    registration: SubjectRegistration
    resync_blocked_reason: str | None = None


SubjectProvisioningResult = (
    SubjectProvisioningCreated | SubjectProvisioningAlreadyExists | GuildProvisioningBlocked
)


@dataclass(frozen=True, slots=True)
class Resolved:
    """DM or in-guild routing resolved to exactly one subject."""

    subject_id: SubjectId


@dataclass(frozen=True, slots=True)
class NeedsDisambiguation:
    """DM routing could not pick one subject; caller must prompt or handle empty eligibility."""

    eligible_subjects: tuple[SubjectId, ...]


@dataclass(frozen=True, slots=True)
class UnknownGuild:
    """In-guild turn referenced a guild absent from the subject registry."""


SubjectResolution = Resolved | NeedsDisambiguation | UnknownGuild
