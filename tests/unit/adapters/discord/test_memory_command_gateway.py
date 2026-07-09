"""Unit tests for the student memory command gateway."""

from __future__ import annotations

from datetime import UTC, datetime, time

from tests.fakes.follow_up import FakeFollowUpStore
from tests.fakes.memory_store import FakeMemoryStore

from discord_bot.adapters.discord.memory_command_gateway import (
    MEMORY_CLEARED_REPLY,
    MEMORY_UNREGISTERED_REPLY,
    NO_MEMORY_REPLY,
    PROFILE_RESET_REPLY,
    MemoryCommandGateway,
)
from discord_bot.domain.models import (
    ActiveSpecialist,
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    StmSnapshot,
    SubjectDisplayName,
    SubjectId,
    SubjectRegistration,
    UserId,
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


def _gateway() -> tuple[MemoryCommandGateway, FakeMemoryStore, FakeFollowUpStore]:
    memory_store = FakeMemoryStore()
    follow_up_store = FakeFollowUpStore()
    registry = InMemorySubjectRegistry(registrations={SUBJECT: _registration()})
    gateway = MemoryCommandGateway(
        subject_registry=registry,
        memory_store=memory_store,
        follow_up_store=follow_up_store,
    )
    return gateway, memory_store, follow_up_store


async def _seed_stm(memory_store: FakeMemoryStore) -> None:
    await memory_store.save_stm(
        user_id=USER,
        subject_id=SUBJECT,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="límites y continuidad",
            last_turn_at=datetime(2026, 7, 8, 15, 30, tzinfo=UTC),
            confidence=0.9,
            active_specialist=ActiveSpecialist.TUTOR,
        ),
    )


async def test_mi_historial_summarizes_own_memory_only() -> None:
    gateway, memory_store, _ = _gateway()
    await _seed_stm(memory_store)

    reply = await gateway.handle_mi_historial(guild_id="guild-1", user_id="42")

    assert "límites y continuidad" in reply
    assert "tutoría pedagógica" in reply
    assert "2026-07-08 15:30" in reply
    assert "/borrar-historial" in reply


async def test_mi_historial_without_memory_explains_minimal_storage() -> None:
    gateway, _, _ = _gateway()

    reply = await gateway.handle_mi_historial(guild_id="guild-1", user_id="42")

    assert reply == NO_MEMORY_REPLY


async def test_mi_historial_does_not_leak_other_users_memory() -> None:
    gateway, memory_store, _ = _gateway()
    await _seed_stm(memory_store)

    reply = await gateway.handle_mi_historial(guild_id="guild-1", user_id="otro-99")

    assert reply == NO_MEMORY_REPLY


async def test_borrar_historial_clears_only_that_subject_partition() -> None:
    gateway, memory_store, _ = _gateway()
    await _seed_stm(memory_store)
    other_subject = SubjectId("otra")
    await memory_store.save_stm(
        user_id=USER,
        subject_id=other_subject,
        snapshot=StmSnapshot(
            subject_id=other_subject,
            active_intent="grafos",
            last_turn_at=datetime(2026, 7, 8, 16, 0, tzinfo=UTC),
            confidence=0.9,
            active_specialist=None,
        ),
    )

    reply = await gateway.handle_borrar_historial(guild_id="guild-1", user_id="42")

    assert reply == MEMORY_CLEARED_REPLY
    assert await memory_store.load_stm(user_id=USER, subject_id=SUBJECT) is None
    assert await memory_store.load_stm(user_id=USER, subject_id=other_subject) is not None


async def test_restablecer_perfil_resets_follow_up_preferences() -> None:
    gateway, _, follow_up_store = _gateway()
    await follow_up_store.set_follow_up(
        user_id=USER, subject_id=SUBJECT, enabled=True, dm_contactable=True
    )

    reply = await gateway.handle_restablecer_perfil(guild_id="guild-1", user_id="42")

    assert reply == PROFILE_RESET_REPLY
    preferences = await follow_up_store.get_preferences(user_id=USER, subject_id=SUBJECT)
    assert preferences.dm_contactable is False


async def test_unregistered_guild_is_rejected_for_all_commands() -> None:
    gateway, memory_store, _ = _gateway()
    await _seed_stm(memory_store)

    for handler in (
        gateway.handle_mi_historial,
        gateway.handle_borrar_historial,
        gateway.handle_restablecer_perfil,
    ):
        reply = await handler(guild_id="guild-x", user_id="42")
        assert reply == MEMORY_UNREGISTERED_REPLY

    assert await memory_store.load_stm(user_id=USER, subject_id=SUBJECT) is not None


def test_register_memory_commands_adds_three_student_commands() -> None:
    import discord
    from discord import app_commands

    from discord_bot.adapters.discord.teacher_slash_commands import register_memory_commands

    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    gateway, _, _ = _gateway()

    register_memory_commands(tree, gateway)

    names = {command.name for command in tree.get_commands()}
    assert names == {"mi-historial", "borrar-historial", "restablecer-perfil"}
