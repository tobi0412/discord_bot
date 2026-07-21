"""Behavior tests for the /ayuda help command."""

from __future__ import annotations

import discord
from discord import app_commands
from tests.fakes.slash_command_ingress import make_slash_command_ingress
from tests.fakes.subject_registry import make_subject_registry

from discord_bot.adapters.discord.slash_command_ingress import (
    AYUDA_UNREGISTERED_REPLY,
    SlashCommandIngress,
)
from discord_bot.domain.models import GuildId, SubjectId

GUILD = GuildId("guild-1")
SUBJECT = SubjectId("math")


def _ingress() -> SlashCommandIngress:
    registry = make_subject_registry(guild_to_subject={GUILD: SUBJECT})
    return make_slash_command_ingress(subject_registry=registry)


async def test_student_gets_general_help_without_teacher_section() -> None:
    ingress = _ingress()

    reply = await ingress.handle_ayuda(guild_id=str(GUILD), role_ids=("math-student-role",))

    assert "Cómo funciona el bot" in reply
    assert "<#math-student-public>" in reply
    assert "Comandos para docentes" not in reply


async def test_teacher_role_appends_teacher_commands() -> None:
    ingress = _ingress()

    reply = await ingress.handle_ayuda(guild_id=str(GUILD), role_ids=("math-teacher-role",))

    assert "Comandos para docentes" in reply
    assert "/actualizar-catedra" in reply


async def test_assistant_role_appends_teacher_commands() -> None:
    ingress = _ingress()

    reply = await ingress.handle_ayuda(guild_id=str(GUILD), role_ids=("math-assistant-role",))

    assert "Comandos para docentes" in reply


async def test_unregistered_guild_returns_unregistered_reply() -> None:
    ingress = _ingress()

    reply = await ingress.handle_ayuda(guild_id="guild-desconocido", role_ids=())

    assert reply == AYUDA_UNREGISTERED_REPLY


async def test_missing_guild_returns_unregistered_reply() -> None:
    ingress = _ingress()

    reply = await ingress.handle_ayuda(guild_id=None, role_ids=())

    assert reply == AYUDA_UNREGISTERED_REPLY


def test_register_help_command_adds_ayuda() -> None:
    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    ingress = _ingress()

    ingress.register_help_command(tree)

    names = {command.name for command in tree.get_commands()}
    assert names == {"ayuda"}


def test_register_guild_commands_includes_ayuda() -> None:
    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    ingress = _ingress()

    ingress.register_guild_commands(tree)

    names = {command.name for command in tree.get_commands()}
    assert "ayuda" in names
