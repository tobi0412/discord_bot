"""Unit tests for the Discord teacher command gateway and slash registration."""

from __future__ import annotations

from datetime import time

import discord
from discord import app_commands
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher
from tests.fakes.slash_command_ingress import make_slash_command_ingress

from discord_bot.adapters.discord.teacher_command_gateway import (
    DIGEST_PUBLISHED_REPLY,
    INVALID_FIELDS_REPLY,
    UNAUTHORIZED_DIGEST_REPLY,
    UNREGISTERED_GUILD_REPLY,
    TeacherCommandGateway,
    wrong_channel_reply,
)
from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigUpdateConfirmationRequest,
    TeacherCommand,
    TeacherIngestRequest,
    TeacherIngestResult,
    TeacherIngestUnavailable,
)
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    DiscordSurface,
    GuildId,
    ParticipantRole,
    SubjectDisplayName,
    SubjectId,
)
from discord_bot.domain.ports.digest_builder import DigestPayload
from discord_bot.domain.ports.outbound_dispatcher import OutboundEmbed
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry

SUBJECT = SubjectId("math")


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


class RecordingIngestHandler:
    def __init__(self, *, body: str = "resultado A6") -> None:
        self.requests: list[TeacherIngestRequest | ConfigUpdateConfirmationRequest] = []
        self._body = body

    async def __call__(
        self,
        request: TeacherIngestRequest | ConfigUpdateConfirmationRequest,
    ) -> TeacherIngestResult:
        self.requests.append(request)
        return TeacherIngestUnavailable(body=self._body)


def _gateway(
    *,
    handler: RecordingIngestHandler | None = None,
    dispatcher: FakeOutboundDispatcher | None = None,
) -> tuple[TeacherCommandGateway, RecordingIngestHandler, FakeOutboundDispatcher]:
    resolved_handler = handler or RecordingIngestHandler()
    resolved_dispatcher = dispatcher or FakeOutboundDispatcher()
    registry = InMemorySubjectRegistry(registrations={SUBJECT: _registration()})
    gateway = TeacherCommandGateway(
        subject_registry=registry,
        ingest_handler=resolved_handler,
        outbound_dispatcher=resolved_dispatcher,
    )
    return gateway, resolved_handler, resolved_dispatcher


async def test_actualizar_catedra_routes_normalized_request_ephemeral_without_channel() -> None:
    gateway, handler, dispatcher = _gateway()

    reply = await gateway.handle_actualizar_catedra(
        guild_id="guild-1",
        channel_id="101",
        user_id="teacher-7",
        role_ids=("teacher-role",),
        text="El parcial pasa al 20/08.",
    )

    assert reply.body == "resultado A6"
    assert reply.pending_fields == ()
    assert len(handler.requests) == 1
    request = handler.requests[0]
    assert isinstance(request, TeacherIngestRequest)
    assert request.command is TeacherCommand.ACTUALIZAR_CATEDRA
    assert request.subject_id == SUBJECT
    assert request.role is ParticipantRole.TEACHER
    assert request.surface is DiscordSurface.TEACHER_MATERIAL
    assert dispatcher.publishes == []


async def test_wrong_channel_is_rejected_before_ingest() -> None:
    gateway, handler, dispatcher = _gateway()

    reply = await gateway.handle_actualizar_catedra(
        guild_id="guild-1",
        channel_id="100",
        user_id="teacher-7",
        role_ids=("teacher-role",),
        text="El parcial pasa al 20/08.",
    )

    assert reply.body == wrong_channel_reply(teacher_material_channel_id="101")
    assert "<#101>" in reply.body
    assert handler.requests == []
    assert dispatcher.publishes == []


async def test_unregistered_guild_is_rejected() -> None:
    gateway, handler, _ = _gateway()

    reply = await gateway.handle_actualizar_catedra(
        guild_id="guild-unknown",
        channel_id="101",
        user_id="teacher-7",
        role_ids=("teacher-role",),
        text="novedades",
    )

    assert reply.body == UNREGISTERED_GUILD_REPLY
    assert handler.requests == []


async def test_confirmar_catedra_parses_draft_and_fields() -> None:
    gateway, handler, dispatcher = _gateway()

    reply = await gateway.handle_confirmar_catedra(
        guild_id="guild-1",
        channel_id="101",
        user_id="assistant-3",
        role_ids=("assistant-role",),
        draft_id=" draft-9 ",
        fields_raw="dates, active_evaluables",
    )

    assert reply.body == "resultado A6"
    assert dispatcher.publishes == []
    request = handler.requests[0]
    assert isinstance(request, ConfigUpdateConfirmationRequest)
    assert str(request.draft_id) == "draft-9"
    assert request.fields == (
        ConfigStoreField.DATES,
        ConfigStoreField.ACTIVE_EVALUABLES,
    )
    assert request.role is ParticipantRole.ASSISTANT


async def test_confirmar_catedra_rejects_unknown_fields_without_ingest() -> None:
    gateway, handler, _ = _gateway()

    reply = await gateway.handle_confirmar_catedra(
        guild_id="guild-1",
        channel_id="101",
        user_id="teacher-7",
        role_ids=("teacher-role",),
        draft_id="draft-9",
        fields_raw="dates, notas",
    )

    assert reply.body == INVALID_FIELDS_REPLY
    assert handler.requests == []


async def test_incorporar_material_builds_content_request_with_source_label() -> None:
    gateway, handler, _ = _gateway()

    await gateway.handle_incorporar_material(
        guild_id="guild-1",
        channel_id="101",
        user_id="teacher-7",
        role_ids=("teacher-role",),
        content="Apunte de límites.",
        source_label="apunte.md",
    )

    request = handler.requests[0]
    assert isinstance(request, TeacherIngestRequest)
    assert request.command is TeacherCommand.INCORPORAR_MATERIAL
    assert request.text == "Apunte de límites."
    assert request.source_label == "apunte.md"


async def test_student_role_reaches_ingest_where_a6_revalidates() -> None:
    gateway, handler, _ = _gateway()

    await gateway.handle_actualizar_catedra(
        guild_id="guild-1",
        channel_id="101",
        user_id="student-1",
        role_ids=("student-role",),
        text="quiero cambiar el parcial",
    )

    request = handler.requests[0]
    assert isinstance(request, TeacherIngestRequest)
    assert request.role is ParticipantRole.STUDENT


def test_register_teacher_commands_adds_all_commands() -> None:
    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    gateway, _, _ = _gateway()
    ingress = make_slash_command_ingress(teacher_gateway=gateway)

    ingress.register_teacher_commands(tree)

    names = {command.name for command in tree.get_commands()}
    assert names == {
        "actualizar-catedra",
        "incorporar-material",
        "digest-feedback",
    }


def test_register_teacher_commands_hide_from_students_by_default() -> None:
    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    gateway, _, _ = _gateway()
    ingress = make_slash_command_ingress(teacher_gateway=gateway)

    ingress.register_teacher_commands(tree)

    for command in tree.get_commands():
        assert command.default_permissions is not None
        assert command.default_permissions.manage_messages is True


class FixedDigestBuilder:
    def __init__(self, body: str = "resumen de feedback") -> None:
        self.body = body
        self.requested_subjects: list[SubjectId] = []

    async def build(self, *, subject_id: SubjectId) -> DigestPayload:
        self.requested_subjects.append(subject_id)
        return DigestPayload(
            body=self.body,
            embed=OutboundEmbed(title="Resumen", description=self.body),
        )


def _digest_gateway() -> tuple[TeacherCommandGateway, FixedDigestBuilder, FakeOutboundDispatcher]:
    builder = FixedDigestBuilder()
    dispatcher = FakeOutboundDispatcher()
    registry = InMemorySubjectRegistry(registrations={SUBJECT: _registration()})
    gateway = TeacherCommandGateway(
        subject_registry=registry,
        ingest_handler=RecordingIngestHandler(),
        outbound_dispatcher=dispatcher,
        feedback_digest_builder=builder,
    )
    return gateway, builder, dispatcher


async def test_digest_feedback_publishes_to_digest_surface() -> None:
    gateway, builder, dispatcher = _digest_gateway()

    reply = await gateway.handle_digest_feedback(
        guild_id="guild-1",
        channel_id="101",
        user_id="teacher-7",
        role_ids=("teacher-role",),
    )

    assert reply == DIGEST_PUBLISHED_REPLY
    assert builder.requested_subjects == [SUBJECT]
    assert len(dispatcher.publishes) == 1
    publish = dispatcher.publishes[0]
    assert publish.body == "resumen de feedback"
    assert publish.publish_target.discord_surface is DiscordSurface.TEACHER_DIGEST
    assert publish.delivery_options is not None
    assert publish.delivery_options.embed is not None
    assert publish.delivery_options.embed.title == "Resumen"


async def test_digest_feedback_rejects_students_without_building() -> None:
    gateway, builder, dispatcher = _digest_gateway()

    reply = await gateway.handle_digest_feedback(
        guild_id="guild-1",
        channel_id="101",
        user_id="student-1",
        role_ids=("student-role",),
    )

    assert reply == UNAUTHORIZED_DIGEST_REPLY
    assert builder.requested_subjects == []
    assert dispatcher.publishes == []
