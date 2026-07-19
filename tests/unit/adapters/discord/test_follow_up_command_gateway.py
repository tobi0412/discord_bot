"""Unit tests for the follow-up opt-in command gateway and slash registration."""

from __future__ import annotations

from datetime import time

import discord
from discord import app_commands
from tests.fakes.follow_up import FakeFollowUpStore

from discord_bot.adapters.discord.follow_up_command_gateway import (
    FOLLOW_UP_DISABLED_REPLY,
    FOLLOW_UP_ENABLED_REPLY,
    FOLLOW_UP_UNREGISTERED_REPLY,
    FollowUpCommandGateway,
)
from discord_bot.adapters.discord.teacher_slash_commands import (
    register_follow_up_commands,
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
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry

SUBJECT = SubjectId("math")
STUDENT = UserId("student-1")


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


def _gateway() -> tuple[FollowUpCommandGateway, FakeFollowUpStore]:
    store = FakeFollowUpStore()
    gateway = FollowUpCommandGateway(
        subject_registry=InMemorySubjectRegistry(registrations={SUBJECT: _registration()}),
        follow_up_store=store,
    )
    return gateway, store


async def test_activar_opts_in_with_dm_consent() -> None:
    gateway, store = _gateway()

    reply = await gateway.handle_seguimiento(guild_id="guild-1", user_id=str(STUDENT), enabled=True)

    assert reply == FOLLOW_UP_ENABLED_REPLY
    preferences = await store.get_preferences(user_id=STUDENT, subject_id=SUBJECT)
    assert preferences.follow_up_enabled is True
    assert preferences.dm_contactable is True


async def test_desactivar_opts_out() -> None:
    gateway, store = _gateway()
    await gateway.handle_seguimiento(guild_id="guild-1", user_id=str(STUDENT), enabled=True)

    reply = await gateway.handle_seguimiento(
        guild_id="guild-1", user_id=str(STUDENT), enabled=False
    )

    assert reply == FOLLOW_UP_DISABLED_REPLY
    preferences = await store.get_preferences(user_id=STUDENT, subject_id=SUBJECT)
    assert preferences.follow_up_enabled is False


async def test_unregistered_guild_changes_nothing() -> None:
    gateway, store = _gateway()

    reply = await gateway.handle_seguimiento(
        guild_id="guild-desconocido", user_id=str(STUDENT), enabled=True
    )

    assert reply == FOLLOW_UP_UNREGISTERED_REPLY
    preferences = await store.get_preferences(user_id=STUDENT, subject_id=SUBJECT)
    assert preferences.follow_up_enabled is True
    assert preferences.dm_contactable is False


def test_register_follow_up_commands_adds_both_commands() -> None:
    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    gateway, _ = _gateway()

    register_follow_up_commands(tree, gateway)

    names = {command.name for command in tree.get_commands()}
    assert names == {"seguimiento-activar", "seguimiento-desactivar"}
