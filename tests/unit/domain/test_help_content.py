"""Behavior tests for the shared /ayuda and welcome-DM copy."""

from __future__ import annotations

from discord_bot.domain.help_content import (
    ayuda_reply,
    resync_blocked_section,
    welcome_dm_body,
)

DISCORD_MESSAGE_LIMIT = 2000


def test_student_reply_explains_bot_without_teacher_section() -> None:
    reply = ayuda_reply(is_staff=False, student_channel_id="111")

    assert "Cómo funciona el bot" in reply
    assert "<#111>" in reply
    assert "/feedback" in reply
    assert "/mi-historial" in reply
    assert "/seguimiento-activar" in reply
    assert "Comandos para docentes" not in reply


def test_staff_reply_appends_teacher_commands() -> None:
    reply = ayuda_reply(is_staff=True, student_channel_id="111")

    assert "Comandos para docentes" in reply
    assert "/actualizar-catedra" in reply
    assert "/incorporar-material" in reply
    assert "/digest-feedback" in reply


def test_reply_falls_back_to_plain_channel_name() -> None:
    reply = ayuda_reply(is_staff=False, student_channel_id=None)

    assert "#bot-estudiantes" in reply
    assert "<#" not in reply


def test_both_reply_variants_fit_one_discord_message() -> None:
    for is_staff in (False, True):
        reply = ayuda_reply(is_staff=is_staff, student_channel_id="1234567890123456789")
        assert len(reply) <= DISCORD_MESSAGE_LIMIT


def test_welcome_dm_names_guild_next_steps_and_ayuda() -> None:
    body = welcome_dm_body(
        guild_name="Sistemas Multiagente",
        student_channel_id="111",
        teacher_material_channel_id="222",
    )

    assert "Sistemas Multiagente" in body
    assert "<#111>" in body
    assert "<#222>" in body
    assert "/actualizar-catedra" in body
    assert "/incorporar-material" in body
    assert "/ayuda" in body


def test_welcome_dm_falls_back_to_plain_channel_names() -> None:
    body = welcome_dm_body(
        guild_name="Math",
        student_channel_id=None,
        teacher_material_channel_id=None,
    )

    assert "#bot-estudiantes" in body
    assert "#bot-material-docente" in body
    assert "<#" not in body


def test_resync_section_role_hierarchy_asks_to_raise_the_bot_role() -> None:
    section = resync_blocked_section(
        "role_hierarchy",
        teacher_material_channel_id="1",
        teacher_digest_channel_id="2",
        teacher_crisis_channel_id="3",
    )

    assert "Atención" in section
    assert "Estudiante" in section
    assert "Docente" in section
    assert "Ayudante" in section
    assert "<#" not in section


def test_resync_section_channel_access_names_the_teacher_channels() -> None:
    section = resync_blocked_section(
        "channel_inaccessible",
        teacher_material_channel_id="1",
        teacher_digest_channel_id="2",
        teacher_crisis_channel_id="3",
    )

    assert "Atención" in section
    assert "Ver canal" in section
    assert "<#1>, <#2> y <#3>" in section


def test_resync_section_falls_back_to_plain_channel_names() -> None:
    section = resync_blocked_section(
        "missing_permissions",
        teacher_material_channel_id=None,
        teacher_digest_channel_id=None,
        teacher_crisis_channel_id=None,
    )

    assert "#bot-material-docente" in section
    assert "#bot-feedback-docente" in section
    assert "#bot-crisis-docente" in section
    assert "<#" not in section
