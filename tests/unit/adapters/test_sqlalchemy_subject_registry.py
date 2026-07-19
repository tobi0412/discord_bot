"""Unit tests for SQLAlchemySubjectRegistry using an isolated SQLite database."""

from __future__ import annotations

import tempfile
from dataclasses import replace
from datetime import time
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.sqlalchemy_subject_registry import SqlAlchemySubjectRegistry
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
)
from discord_bot.domain.subject import SubjectRegistration


def _registration() -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=SubjectId("algebra"),
        display_name=SubjectDisplayName("Algebra"),
        guild_id=GuildId("guild-algebra"),
        student_public_channel_id=DiscordChannelId("student-public"),
        teacher_material_channel_id=DiscordChannelId("teacher-material"),
        teacher_digest_channel_id=DiscordChannelId("teacher-digest"),
        teacher_crisis_channel_id=DiscordChannelId("teacher-crisis"),
        student_role_id=DiscordRoleId("student-role"),
        teacher_role_id=DiscordRoleId("teacher-role"),
        assistant_role_id=DiscordRoleId("assistant-role"),
        course_timezone="America/Argentina/Buenos_Aires",
        quiet_hours_start=time(2, 0),
        quiet_hours_end=time(10, 0),
        digest_day=0,
        digest_hour=14,
    )


async def test_sqlalchemy_subject_registry_upserts_and_reads_registration() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'subjects.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            registry = SqlAlchemySubjectRegistry(session)
            registration = _registration()
            updated_registration = replace(
                registration,
                teacher_digest_channel_id=DiscordChannelId("updated-digest"),
            )

            await registry.upsert_registration(registration)
            await registry.upsert_registration(updated_registration)

            by_guild = await registry.subject_for_guild(registration.guild_id)
            by_subject = await registry.registration_for_subject(registration.subject_id)
            all_registrations = await registry.list_subject_registrations()
            missing = await registry.registration_for_subject(SubjectId("missing"))

    assert by_guild == registration.subject_id
    assert by_subject == updated_registration
    assert all_registrations == (updated_registration,)
    assert missing is None
