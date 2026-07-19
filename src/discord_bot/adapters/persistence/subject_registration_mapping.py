"""Map subject registration domain values to persistence rows."""

from __future__ import annotations

from datetime import time

from discord_bot.adapters.persistence.models import SubjectRegistrationRow
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
)
from discord_bot.domain.subject import SubjectRegistration


def time_to_hhmm(value: time) -> str:
    """Return a UTC HH:MM string for a stored schedule time."""
    return f"{value.hour:02d}:{value.minute:02d}"


def hhmm_to_time(value: str) -> time:
    """Parse a HH:MM schedule string."""
    hour_text, minute_text = value.split(":", maxsplit=1)
    return time(hour=int(hour_text), minute=int(minute_text))


def registration_to_row(registration: SubjectRegistration) -> SubjectRegistrationRow:
    """Map a domain registration into a SQLAlchemy row."""
    return SubjectRegistrationRow(
        subject_id=str(registration.subject_id),
        display_name=str(registration.display_name),
        guild_id=str(registration.guild_id),
        student_public_channel_id=str(registration.student_public_channel_id),
        teacher_material_channel_id=str(registration.teacher_material_channel_id),
        teacher_digest_channel_id=str(registration.teacher_digest_channel_id),
        teacher_crisis_channel_id=str(registration.teacher_crisis_channel_id),
        student_role_id=str(registration.student_role_id),
        teacher_role_id=str(registration.teacher_role_id),
        assistant_role_id=str(registration.assistant_role_id),
        course_timezone=registration.course_timezone,
        quiet_hours_start=time_to_hhmm(registration.quiet_hours_start),
        quiet_hours_end=time_to_hhmm(registration.quiet_hours_end),
        digest_day=registration.digest_day,
        digest_hour=registration.digest_hour,
    )


def row_to_registration(row: SubjectRegistrationRow) -> SubjectRegistration:
    """Map a SQLAlchemy row into a domain registration."""
    return SubjectRegistration(
        subject_id=SubjectId(row.subject_id),
        display_name=SubjectDisplayName(row.display_name),
        guild_id=GuildId(row.guild_id),
        student_public_channel_id=DiscordChannelId(row.student_public_channel_id),
        teacher_material_channel_id=DiscordChannelId(row.teacher_material_channel_id),
        teacher_digest_channel_id=DiscordChannelId(row.teacher_digest_channel_id),
        teacher_crisis_channel_id=DiscordChannelId(row.teacher_crisis_channel_id),
        student_role_id=DiscordRoleId(row.student_role_id),
        teacher_role_id=DiscordRoleId(row.teacher_role_id),
        assistant_role_id=DiscordRoleId(row.assistant_role_id),
        course_timezone=row.course_timezone,
        quiet_hours_start=hhmm_to_time(row.quiet_hours_start),
        quiet_hours_end=hhmm_to_time(row.quiet_hours_end),
        digest_day=row.digest_day,
        digest_hour=row.digest_hour,
    )
