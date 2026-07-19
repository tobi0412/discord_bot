"""Test helpers for SubjectRegistry construction."""

from __future__ import annotations

from datetime import time

from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry


def make_subject_registration(
    *,
    subject_id: SubjectId,
    guild_id: GuildId,
    display_name: SubjectDisplayName | None = None,
    student_role_id: DiscordRoleId | None = None,
) -> SubjectRegistration:
    """Build a complete subject registration for tests."""
    suffix = str(subject_id)
    return SubjectRegistration(
        subject_id=subject_id,
        display_name=display_name or SubjectDisplayName(str(subject_id).replace("-", " ").title()),
        guild_id=guild_id,
        student_public_channel_id=DiscordChannelId(f"{suffix}-student-public"),
        teacher_material_channel_id=DiscordChannelId(f"{suffix}-teacher-material"),
        teacher_digest_channel_id=DiscordChannelId(f"{suffix}-teacher-digest"),
        teacher_crisis_channel_id=DiscordChannelId(f"{suffix}-teacher-crisis"),
        student_role_id=student_role_id or DiscordRoleId(f"{suffix}-student-role"),
        teacher_role_id=DiscordRoleId(f"{suffix}-teacher-role"),
        assistant_role_id=DiscordRoleId(f"{suffix}-assistant-role"),
        course_timezone="America/Argentina/Buenos_Aires",
        quiet_hours_start=time(2, 0),
        quiet_hours_end=time(10, 0),
        digest_day=0,
        digest_hour=14,
    )


def make_subject_registry(
    *,
    guild_to_subject: dict[GuildId, SubjectId] | None = None,
    registrations: dict[SubjectId, SubjectRegistration] | None = None,
) -> InMemorySubjectRegistry:
    built_registrations = dict(registrations or {})
    for guild_id, subject_id in (guild_to_subject or {}).items():
        built_registrations.setdefault(
            subject_id,
            make_subject_registration(subject_id=subject_id, guild_id=guild_id),
        )
    return InMemorySubjectRegistry(
        registrations=built_registrations,
    )
