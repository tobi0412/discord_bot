"""Unit tests for subject_registry seed input parsing."""

from __future__ import annotations

from datetime import time

import pytest

from discord_bot.adapters.persistence.subject_registry_seed import (
    load_registration_payload,
    registration_from_mapping,
)
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
)
from discord_bot.domain.subject import SubjectRegistration


def _payload() -> dict[str, object]:
    return {
        "subject_id": "algebra",
        "display_name": "Algebra",
        "guild_id": "guild-algebra",
        "student_public_channel_id": "channel-student",
        "teacher_material_channel_id": "channel-material",
        "teacher_digest_channel_id": "channel-digest",
        "teacher_crisis_channel_id": "channel-crisis",
        "student_role_id": "role-student",
        "teacher_role_id": "role-teacher",
        "assistant_role_id": "role-assistant",
        "course_timezone": "America/Argentina/Buenos_Aires",
        "quiet_hours_start": "02:00",
        "quiet_hours_end": "10:00",
        "digest_day": 0,
        "digest_hour": 14,
    }


def test_registration_from_mapping_validates_and_builds_registration() -> None:
    assert registration_from_mapping(_payload()) == SubjectRegistration(
        subject_id=SubjectId("algebra"),
        display_name=SubjectDisplayName("Algebra"),
        guild_id=GuildId("guild-algebra"),
        student_public_channel_id=DiscordChannelId("channel-student"),
        teacher_material_channel_id=DiscordChannelId("channel-material"),
        teacher_digest_channel_id=DiscordChannelId("channel-digest"),
        teacher_crisis_channel_id=DiscordChannelId("channel-crisis"),
        student_role_id=DiscordRoleId("role-student"),
        teacher_role_id=DiscordRoleId("role-teacher"),
        assistant_role_id=DiscordRoleId("role-assistant"),
        course_timezone="America/Argentina/Buenos_Aires",
        quiet_hours_start=time(2, 0),
        quiet_hours_end=time(10, 0),
        digest_day=0,
        digest_hour=14,
    )


def test_registration_from_mapping_rejects_local_time_shapes() -> None:
    payload = _payload()
    payload["quiet_hours_start"] = "2:00"

    with pytest.raises(ValueError, match="quiet_hours_start must use HH:MM"):
        registration_from_mapping(payload)


def test_registration_from_mapping_rejects_invalid_digest_hour() -> None:
    payload = _payload()
    payload["digest_hour"] = 24

    with pytest.raises(ValueError, match="digest_hour"):
        registration_from_mapping(payload)


def test_load_registration_payload_requires_json_object(tmp_path) -> None:
    path = tmp_path / "subject.json"
    path.write_text("[]", encoding="utf-8")

    with pytest.raises(ValueError, match="JSON object"):
        load_registration_payload(path)
