"""Unit tests for the student feedback slash command gateway and registration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time

import discord
from discord import app_commands
from tests.fakes.crisis_escalation import FakeCrisisEscalation
from tests.fakes.safety_classifier import FakeSafetyClassifier

from discord_bot.adapters.discord.feedback_command_gateway import (
    FEEDBACK_EMPTY_REPLY,
    FEEDBACK_UNAVAILABLE_REPLY,
    FEEDBACK_UNREGISTERED_REPLY,
    FeedbackCommandGateway,
)
from discord_bot.adapters.discord.teacher_slash_commands import register_feedback_commands
from discord_bot.domain.crisis import CRISIS_SUPPORT_BODY
from discord_bot.domain.models import (
    CrisisLevel,
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.domain.turn import SpecialistReply
from discord_bot.graph.agents.a5_feedback import FEEDBACK_STORED_BODY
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


@dataclass
class FakeFeedbackIntake:
    """Records feedback intake calls for gateway tests."""

    reply: SpecialistReply = field(
        default_factory=lambda: SpecialistReply(body=FEEDBACK_STORED_BODY, handoff_required=False)
    )
    messages: list[str] = field(default_factory=list)

    async def handle(self, *, subject_id: SubjectId, message: str) -> SpecialistReply:
        del subject_id
        self.messages.append(message)
        return self.reply


def _gateway(
    *,
    intake: FakeFeedbackIntake | None = None,
    safety: FakeSafetyClassifier | None = None,
    escalation: FakeCrisisEscalation | None = None,
) -> tuple[FeedbackCommandGateway, FakeFeedbackIntake, FakeCrisisEscalation]:
    intake = intake or FakeFeedbackIntake()
    escalation = escalation or FakeCrisisEscalation()
    gateway = FeedbackCommandGateway(
        subject_registry=InMemorySubjectRegistry(registrations={SUBJECT: _registration()}),
        safety_classifier=safety or FakeSafetyClassifier(),
        crisis_escalation=escalation,
        feedback_intake=intake,
    )
    return gateway, intake, escalation


async def test_feedback_stores_through_intake_with_prefixed_message() -> None:
    gateway, intake, _ = _gateway()

    reply = await gateway.handle_feedback(
        guild_id="guild-1",
        user_id=str(STUDENT),
        message="los apuntes están desactualizados",
    )

    assert reply == FEEDBACK_STORED_BODY
    assert intake.messages == ["/feedback los apuntes están desactualizados"]


async def test_unregistered_guild_does_not_call_intake() -> None:
    gateway, intake, _ = _gateway()

    reply = await gateway.handle_feedback(
        guild_id="guild-desconocido",
        user_id=str(STUDENT),
        message="muy buena cursada",
    )

    assert reply == FEEDBACK_UNREGISTERED_REPLY
    assert intake.messages == []


async def test_dm_without_guild_is_rejected() -> None:
    gateway, intake, _ = _gateway()

    reply = await gateway.handle_feedback(
        guild_id=None,
        user_id=str(STUDENT),
        message="muy buena cursada",
    )

    assert reply == FEEDBACK_UNREGISTERED_REPLY
    assert intake.messages == []


async def test_empty_message_returns_prompt_without_intake() -> None:
    gateway, intake, _ = _gateway()

    reply = await gateway.handle_feedback(
        guild_id="guild-1",
        user_id=str(STUDENT),
        message="   ",
    )

    assert reply == FEEDBACK_EMPTY_REPLY
    assert intake.messages == []


async def test_safety_unavailable_fails_closed_without_intake() -> None:
    gateway, intake, _ = _gateway(safety=FakeSafetyClassifier(unavailable=True))

    reply = await gateway.handle_feedback(
        guild_id="guild-1",
        user_id=str(STUDENT),
        message="muy buena cursada",
    )

    assert reply == FEEDBACK_UNAVAILABLE_REPLY
    assert intake.messages == []


async def test_crisis_feedback_escalates_and_returns_support_message() -> None:
    escalation = FakeCrisisEscalation()
    gateway, intake, escalation = _gateway(
        safety=FakeSafetyClassifier(crisis_level=CrisisLevel.SELF_HARM_EXPLICIT),
        escalation=escalation,
    )

    reply = await gateway.handle_feedback(
        guild_id="guild-1",
        user_id=str(STUDENT),
        message="no quiero seguir",
    )

    assert reply == CRISIS_SUPPORT_BODY
    assert intake.messages == []
    assert len(escalation.escalated) == 1
    assert escalation.escalated[0].trigger_message == "no quiero seguir"
    assert escalation.escalated[0].subject_id == SUBJECT


async def test_crisis_escalation_outage_still_returns_support_message() -> None:
    escalation = FakeCrisisEscalation(unavailable=True)
    gateway, intake, escalation = _gateway(
        safety=FakeSafetyClassifier(crisis_level=CrisisLevel.IMMINENT_RISK),
        escalation=escalation,
    )

    reply = await gateway.handle_feedback(
        guild_id="guild-1",
        user_id=str(STUDENT),
        message="estoy en peligro",
    )

    assert reply == CRISIS_SUPPORT_BODY
    assert intake.messages == []
    assert len(escalation.escalated) == 1


def test_register_feedback_commands_adds_feedback_command() -> None:
    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    gateway, _, _ = _gateway()

    register_feedback_commands(tree, gateway)

    names = {command.name for command in tree.get_commands()}
    assert names == {"feedback"}
