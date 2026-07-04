"""Unit tests for the public @mention Discord gateway."""

from __future__ import annotations

from datetime import time

from discord_bot.adapters.discord.public_mention_gateway import PublicMentionGateway
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    DiscordSurface,
    GuildId,
    OriginVisibility,
    ParticipantRole,
    SubjectId,
    SubjectRegistration,
    TurnContext,
)
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry
from discord_bot.infrastructure.in_memory_subject_router import InMemorySubjectRouter


async def test_valid_public_mention_builds_context_and_invokes_turn_handler() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert message.channel.typing_entries == 1
    assert len(handler.calls) == 1
    call = handler.calls[0]
    assert call.turn_context == TurnContext(
        subject_id=SubjectId("math"),
        user_id=call.turn_context.user_id,
        message="¿cuándo es el parcial?",
        origin_visibility=OriginVisibility.PUBLIC,
        role=ParticipantRole.STUDENT,
        channel=call.turn_context.channel,
        validated_code=None,
        stm=None,
    )
    assert str(call.turn_context.user_id) == "42"
    assert call.turn_context.channel.guild_id == GuildId("guild-1")
    assert call.turn_context.channel.channel_id == "100"
    assert call.turn_context.channel.discord_surface == DiscordSurface.STUDENT_PUBLIC
    assert call.publish_target == PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC)
    assert call.content_origin_visibility == OriginVisibility.PUBLIC


async def test_gateway_ignores_bot_authored_messages() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        author_bot=True,
        mention_ids=("999",),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is False
    assert handler.calls == []
    assert message.channel.typing_entries == 0


async def test_gateway_ignores_messages_without_bot_mention() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=(),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is False
    assert handler.calls == []
    assert message.channel.typing_entries == 0


async def test_gateway_ignores_unregistered_guilds_and_wrong_channels() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    unregistered = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="other-guild",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=("student-role",),
    )
    wrong_channel = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="999999",
        author_id="42",
        mention_ids=("999",),
        role_ids=("student-role",),
    )

    assert await gateway.handle_message(message=unregistered, bot_user_id="999") is False
    assert await gateway.handle_message(message=wrong_channel, bot_user_id="999") is False

    assert handler.calls == []
    assert unregistered.channel.typing_entries == 0
    assert wrong_channel.channel.typing_entries == 0


async def test_gateway_ignores_empty_message_after_stripping_bot_mention() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@!999>",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is False
    assert handler.calls == []
    assert message.channel.typing_entries == 0


async def test_gateway_resolves_participant_role_with_configured_precedence() -> None:
    assert await _role_for(role_ids=("student-role",)) == ParticipantRole.STUDENT
    assert await _role_for(role_ids=("assistant-role", "student-role")) == ParticipantRole.ASSISTANT
    assert (
        await _role_for(
            role_ids=("teacher-role", "assistant-role", "student-role"),
        )
        == ParticipantRole.TEACHER
    )
    assert await _role_for(role_ids=("unknown-role",)) == ParticipantRole.UNKNOWN


async def _role_for(
    *,
    role_ids: tuple[str, ...],
) -> ParticipantRole:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=role_ids,
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    return handler.calls[0].turn_context.role


def _gateway(*, handler: RecordingTurnHandler) -> PublicMentionGateway:
    registry = InMemorySubjectRegistry(
        registrations={SubjectId("math"): _registration()},
    )
    router = InMemorySubjectRouter(
        registry,
        dm_candidate_resolver=NoDmCandidates(),
    )
    return PublicMentionGateway(
        subject_router=router,
        subject_registry=registry,
        turn_handler=handler,
    )


def _registration() -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=SubjectId("math"),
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


class NoDmCandidates:
    async def eligible_subjects(self, user_id: object) -> tuple[SubjectId, ...]:
        return ()


class RecordingTurnHandler:
    def __init__(self) -> None:
        self.calls: list[TurnHandlerCall] = []

    async def __call__(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> None:
        self.calls.append(
            TurnHandlerCall(
                turn_context=turn_context,
                publish_target=publish_target,
                content_origin_visibility=content_origin_visibility,
            )
        )


class TurnHandlerCall:
    def __init__(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> None:
        self.turn_context = turn_context
        self.publish_target = publish_target
        self.content_origin_visibility = content_origin_visibility


class FakeMessage:
    def __init__(
        self,
        *,
        content: str,
        guild_id: str | None,
        channel_id: str,
        author_id: str,
        mention_ids: tuple[str, ...],
        role_ids: tuple[str, ...],
        author_bot: bool = False,
    ) -> None:
        self.content = content
        self.guild = FakeGuild(guild_id) if guild_id is not None else None
        self.channel = FakeChannel(channel_id)
        self.author = FakeAuthor(author_id, bot=author_bot, role_ids=role_ids)
        self.mentions = tuple(FakeMention(user_id) for user_id in mention_ids)


class FakeGuild:
    def __init__(self, guild_id: str) -> None:
        self.id = guild_id


class FakeChannel:
    def __init__(self, channel_id: str) -> None:
        self.id = channel_id
        self.typing_entries = 0

    def typing(self) -> FakeTyping:
        return FakeTyping(self)


class FakeTyping:
    def __init__(self, channel: FakeChannel) -> None:
        self._channel = channel

    async def __aenter__(self) -> None:
        self._channel.typing_entries += 1

    async def __aexit__(
        self,
        exc_type: object,
        exc: object,
        traceback: object,
    ) -> None:
        return None


class FakeAuthor:
    def __init__(self, author_id: str, *, bot: bool, role_ids: tuple[str, ...]) -> None:
        self.id = author_id
        self.bot = bot
        self.roles = tuple(FakeRole(role_id) for role_id in role_ids)


class FakeMention:
    def __init__(self, user_id: str) -> None:
        self.id = user_id


class FakeRole:
    def __init__(self, role_id: str) -> None:
        self.id = role_id
