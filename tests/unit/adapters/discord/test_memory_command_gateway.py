"""Unit tests for the student memory command gateway."""

from __future__ import annotations

from datetime import UTC, datetime, time

from tests.fakes.follow_up import FakeFollowUpStore
from tests.fakes.slash_command_ingress import make_slash_command_ingress
from tests.fakes.student_memory_admin import FakeStudentMemoryAdmin

from discord_bot.adapters.discord.slash_command_ingress import (
    MEMORY_CLEARED_REPLY,
    MEMORY_UNREGISTERED_REPLY,
    NO_MEMORY_REPLY,
    PROFILE_RESET_REPLY,
    SlashCommandIngress,
)
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.domain.turn import (
    ActiveSpecialist,
    StmSnapshot,
)
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry

SUBJECT = SubjectId("math")
USER = UserId("42")


def _registration() -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=SUBJECT,
        display_name=SubjectDisplayName("Math"),
        guild_id=GuildId("guild-1"),
        student_public_channel_id=DiscordChannelId("100"),
        teacher_material_channel_id=DiscordChannelId("101"),
        teacher_digest_channel_id=DiscordChannelId("102"),
        teacher_crisis_channel_id=DiscordChannelId("103"),
        student_role_id=DiscordRoleId("student-role"),
        teacher_role_id=DiscordRoleId("teacher-role"),
        assistant_role_id=DiscordRoleId("assistant-role"),
        course_timezone="America/Argentina/Buenos_Aires",
        quiet_hours_start=time(2, 0),
        quiet_hours_end=time(10, 0),
        digest_day=0,
        digest_hour=14,
    )


def _ingress() -> tuple[SlashCommandIngress, FakeStudentMemoryAdmin, FakeFollowUpStore]:
    admin = FakeStudentMemoryAdmin()
    follow_up_store = FakeFollowUpStore()
    registry = InMemorySubjectRegistry(registrations={SUBJECT: _registration()})
    ingress = make_slash_command_ingress(
        subject_registry=registry,
        memory_admin=admin,
        follow_up_store=follow_up_store,
    )
    return ingress, admin, follow_up_store


def _seed_stm(admin: FakeStudentMemoryAdmin) -> None:
    admin.snapshots[(USER, SUBJECT)] = StmSnapshot(
        subject_id=SUBJECT,
        active_intent="límites y continuidad",
        last_turn_at=datetime(2026, 7, 8, 15, 30, tzinfo=UTC),
        confidence=0.9,
        active_specialist=ActiveSpecialist.TUTOR,
    )


async def test_mi_historial_summarizes_own_memory_only() -> None:
    ingress, admin, _ = _ingress()
    _seed_stm(admin)

    reply = await ingress.handle_mi_historial(guild_id="guild-1", user_id="42")

    assert "límites y continuidad" in reply
    assert "tutoría pedagógica" in reply
    assert "<t:1783524600:R>" in reply
    assert "/borrar-historial" in reply


async def test_mi_historial_without_memory_explains_minimal_storage() -> None:
    ingress, _, _ = _ingress()

    reply = await ingress.handle_mi_historial(guild_id="guild-1", user_id="42")

    assert reply == NO_MEMORY_REPLY


async def test_mi_historial_does_not_leak_other_users_memory() -> None:
    ingress, admin, _ = _ingress()
    _seed_stm(admin)

    reply = await ingress.handle_mi_historial(guild_id="guild-1", user_id="otro-99")

    assert reply == NO_MEMORY_REPLY


async def test_borrar_historial_clears_only_that_subject_partition() -> None:
    ingress, admin, _ = _ingress()
    _seed_stm(admin)
    other_subject = SubjectId("otra")
    admin.snapshots[(USER, other_subject)] = StmSnapshot(
        subject_id=other_subject,
        active_intent="grafos",
        last_turn_at=datetime(2026, 7, 8, 16, 0, tzinfo=UTC),
        confidence=0.9,
        active_specialist=None,
    )

    reply = await ingress.handle_borrar_historial(guild_id="guild-1", user_id="42")

    assert reply == MEMORY_CLEARED_REPLY
    assert await admin.summary(user_id=USER, subject_id=SUBJECT) is None
    assert await admin.summary(user_id=USER, subject_id=other_subject) is not None


async def test_restablecer_perfil_resets_follow_up_preferences() -> None:
    ingress, _, follow_up_store = _ingress()
    await follow_up_store.set_follow_up(
        user_id=USER, subject_id=SUBJECT, enabled=True, dm_contactable=True
    )

    reply = await ingress.handle_restablecer_perfil(guild_id="guild-1", user_id="42")

    assert reply == PROFILE_RESET_REPLY
    preferences = await follow_up_store.get_preferences(user_id=USER, subject_id=SUBJECT)
    assert preferences.dm_contactable is False


async def test_unregistered_guild_is_rejected_for_all_commands() -> None:
    ingress, admin, _ = _ingress()
    _seed_stm(admin)

    for handler in (
        ingress.handle_mi_historial,
        ingress.handle_borrar_historial,
        ingress.handle_restablecer_perfil,
    ):
        reply = await handler(guild_id="guild-x", user_id="42")
        assert reply == MEMORY_UNREGISTERED_REPLY

    assert await admin.summary(user_id=USER, subject_id=SUBJECT) is not None


def test_register_memory_commands_adds_three_student_commands() -> None:
    import discord
    from discord import app_commands

    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    ingress, _, _ = _ingress()

    ingress.register_memory_commands(tree)

    names = {command.name for command in tree.get_commands()}
    assert names == {"mi-historial", "borrar-historial", "restablecer-perfil"}


def test_register_memory_commands_require_student_visibility_permission() -> None:
    import discord
    from discord import app_commands

    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    ingress, _, _ = _ingress()

    ingress.register_memory_commands(tree)

    for command in tree.get_commands():
        assert command.default_permissions is not None
        assert command.default_permissions.pin_messages is True
