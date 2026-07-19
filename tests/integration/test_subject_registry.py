"""Integration tests for SQLAlchemy-backed SubjectRegistry."""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import time

import pytest
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.models import SubjectRegistrationRow
from discord_bot.adapters.persistence.sqlalchemy_subject_registry import SqlAlchemySubjectRegistry
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
)
from discord_bot.domain.subject import SubjectRegistration


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url is None or url.strip() == "":
        pytest.skip("DATABASE_URL is required for subject_registry integration tests")
    return url


def _registration() -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=SubjectId("integration-subject-registry"),
        display_name=SubjectDisplayName("Integration Subject Registry"),
        guild_id=GuildId("integration-guild-subject-registry"),
        student_public_channel_id=DiscordChannelId("integration-student-public"),
        teacher_material_channel_id=DiscordChannelId("integration-teacher-material"),
        teacher_digest_channel_id=DiscordChannelId("integration-teacher-digest"),
        teacher_crisis_channel_id=DiscordChannelId("integration-teacher-crisis"),
        student_role_id=DiscordRoleId("integration-student-role"),
        teacher_role_id=DiscordRoleId("integration-teacher-role"),
        assistant_role_id=DiscordRoleId("integration-assistant-role"),
        course_timezone="America/Argentina/Buenos_Aires",
        quiet_hours_start=time(2, 0),
        quiet_hours_end=time(10, 0),
        digest_day=0,
        digest_hour=14,
    )


@pytest.mark.integration
async def test_sqlalchemy_subject_registry_upserts_and_reads_registration() -> None:
    database_url = _database_url()
    upgrade_to_head(database_url)
    engine = create_engine(database_url)
    registration = _registration()

    with Session(engine) as session:
        session.execute(
            delete(SubjectRegistrationRow).where(
                SubjectRegistrationRow.subject_id == str(registration.subject_id)
            )
        )
        session.commit()

        registry = SqlAlchemySubjectRegistry(session)
        await registry.upsert_registration(registration)
        updated_registration = replace(
            registration,
            teacher_digest_channel_id=DiscordChannelId("updated-digest"),
        )
        await registry.upsert_registration(updated_registration)

        assert await registry.subject_for_guild(registration.guild_id) == registration.subject_id
        assert (
            await registry.registration_for_subject(registration.subject_id) == updated_registration
        )
        assert registration.subject_id in {
            item.subject_id for item in await registry.list_subject_registrations()
        }

        session.execute(
            delete(SubjectRegistrationRow).where(
                SubjectRegistrationRow.subject_id == str(registration.subject_id)
            )
        )
        session.commit()
