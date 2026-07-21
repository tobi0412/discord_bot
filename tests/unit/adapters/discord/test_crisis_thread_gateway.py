"""Unit tests for Discord crisis thread gateway."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import discord

from discord_bot.adapters.discord.crisis_thread_buttons import encode_crisis_thread_custom_id
from discord_bot.adapters.discord.crisis_thread_gateway import DiscordCrisisThreadGateway
from discord_bot.domain.crisis import (
    CrisisDmHistoryFetched,
    CrisisPackage,
    CrisisThreadCreated,
    CrisisThreadNotFound,
    CrisisThreadUpdated,
    CrisisTranscriptExpansion,
    CrisisTranscriptExpansionPublished,
    GatewayFailed,
)
from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisLevel,
    CrisisThreadRef,
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    OriginVisibility,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry

SUBJECT = SubjectId("math")
USER = UserId("42")
CASE_ID = CrisisCaseId("case-1")
NOW = datetime(2026, 7, 7, 12, 0, tzinfo=UTC)


class FakeThread:
    def __init__(self, *, thread_id: int = 9001, send_error: Exception | None = None) -> None:
        self.id = thread_id
        self.sent: list[dict[str, object]] = []
        self.send_error = send_error

    async def send(self, content: str = "", **kwargs: object) -> object:
        if self.send_error is not None:
            raise self.send_error
        self.sent.append({"content": content, **kwargs})
        return object()


class FakeParentChannel:
    def __init__(
        self,
        thread: FakeThread | None = None,
        *,
        guild: FakeGuild | None = None,
    ) -> None:
        self.thread = thread or FakeThread()
        self.guild = guild
        self.create_thread_calls: list[dict[str, object]] = []

    async def create_thread(self, **kwargs: object) -> FakeThread:
        self.create_thread_calls.append(kwargs)
        return self.thread


class FakeGuildMember:
    def __init__(
        self,
        *,
        member_id: int,
        name: str = "student_user",
        nick: str | None = "Lucas QA",
        global_name: str | None = None,
    ) -> None:
        self.id = member_id
        self.name = name
        self.nick = nick
        self.global_name = global_name


class FakeGuild:
    def __init__(self, members: dict[int, FakeGuildMember] | None = None) -> None:
        self._members = members or {}
        self.fetch_member_calls: list[int] = []

    def get_member(self, user_id: int) -> FakeGuildMember | None:
        return self._members.get(user_id)

    async def fetch_member(self, user_id: int) -> FakeGuildMember:
        self.fetch_member_calls.append(user_id)
        member = self._members.get(user_id)
        if member is None:
            raise _discord_not_found()
        return member


class FakeUser:
    def __init__(self, dm_channel: object) -> None:
        self.dm_channel = dm_channel

    async def create_dm(self) -> object:
        return self.dm_channel


class FakeAuthor:
    def __init__(self, *, author_id: int, bot: bool) -> None:
        self.id = author_id
        self.bot = bot


class FakeMessage:
    def __init__(self, *, content: str, created_at: datetime, author: FakeAuthor) -> None:
        self.content = content
        self.created_at = created_at
        self.author = author


class FakeHistory:
    def __init__(self, messages: tuple[FakeMessage, ...]) -> None:
        self._messages = messages

    def __aiter__(self) -> FakeHistory:
        self._index = 0
        return self

    async def __anext__(self) -> FakeMessage:
        if self._index >= len(self._messages):
            raise StopAsyncIteration
        message = self._messages[self._index]
        self._index += 1
        return message


class FakeDmChannel:
    def __init__(self, messages: tuple[FakeMessage, ...]) -> None:
        self.messages = messages
        self.history_calls: list[dict[str, object]] = []

    def history(self, **kwargs: object) -> FakeHistory:
        self.history_calls.append(kwargs)
        return FakeHistory(self.messages)


class FakeDiscordClient:
    def __init__(self, *, ready: bool = True) -> None:
        self.ready = ready
        self.channels: dict[int, object] = {}
        self.fetched_channels: dict[int, object] = {}
        self.fetch_channel_calls: list[int] = []
        self.users: dict[int, FakeUser] = {}
        self.fetched_users: dict[int, FakeUser] = {}
        self.fetch_user_calls: list[int] = []
        self.fetch_channel_error: Exception | None = None
        self.fetch_user_error: Exception | None = None

    def is_ready(self) -> bool:
        return self.ready

    def get_channel(self, channel_id: int) -> object | None:
        return self.channels.get(channel_id)

    async def fetch_channel(self, channel_id: int) -> object | None:
        self.fetch_channel_calls.append(channel_id)
        if self.fetch_channel_error is not None:
            raise self.fetch_channel_error
        return self.fetched_channels.get(channel_id)

    def get_user(self, user_id: int) -> FakeUser | None:
        return self.users.get(user_id)

    async def fetch_user(self, user_id: int) -> FakeUser | None:
        self.fetch_user_calls.append(user_id)
        if self.fetch_user_error is not None:
            raise self.fetch_user_error
        return self.fetched_users.get(user_id)


async def test_create_thread_uses_registered_teacher_crisis_channel() -> None:
    guild = FakeGuild(members={42: FakeGuildMember(member_id=42, nick="Lucas QA")})
    parent = FakeParentChannel(thread=FakeThread(thread_id=9001), guild=guild)
    client = FakeDiscordClient()
    client.channels[1004] = parent
    gateway = _gateway(client=client)

    result = await gateway.create_thread(_package())

    assert result == CrisisThreadCreated(thread_ref=CrisisThreadRef("9001"))
    assert parent.create_thread_calls == [{"name": "crisis-case-1"}]
    content = str(parent.thread.sent[0]["content"])
    assert content.startswith("<@&2002> <@&2003> — **Nuevo caso de crisis**")
    assert "Crisis case: case-1" in content
    assert "Estudiante: <@42> (Lucas QA) — ID: 42" in content
    assert "<t:1783425600:F> (<t:1783425600:R>)" in content
    assert "@bot ampliar-historial-dm" not in content
    assert "@bot cerrar-caso" not in content
    view = parent.thread.sent[0]["view"]
    labels = [item.label for item in view.children]  # type: ignore[attr-defined]
    custom_ids = [item.custom_id for item in view.children]  # type: ignore[attr-defined]
    assert labels == ["Ampliar historial DM", "Cerrar caso"]
    assert custom_ids == [
        encode_crisis_thread_custom_id(case_id="case-1", action="expand"),
        encode_crisis_thread_custom_id(case_id="case-1", action="close"),
    ]
    assert parent.thread.sent[0]["allowed_mentions"].users is True
    assert parent.thread.sent[0]["allowed_mentions"].roles is True
    assert "student: No puedo seguir" in content


async def test_create_thread_falls_back_when_member_not_in_guild() -> None:
    parent = FakeParentChannel(thread=FakeThread(thread_id=9001), guild=FakeGuild())
    client = FakeDiscordClient()
    client.channels[1004] = parent
    gateway = _gateway(client=client)

    await gateway.create_thread(_package())

    content = str(parent.thread.sent[0]["content"])
    assert "Estudiante: <@42> — ID: 42 (no encontrado en el servidor)" in content


async def test_update_thread_does_not_ping_staff_or_attach_action_buttons() -> None:
    thread = FakeThread(thread_id=9001)
    client = FakeDiscordClient()
    client.channels[9001] = thread
    gateway = _gateway(client=client)

    result = await gateway.update_thread(
        thread_ref=CrisisThreadRef("9001"),
        package=_package(trigger_message="Actualización"),
    )

    assert result == CrisisThreadUpdated(thread_ref=CrisisThreadRef("9001"))
    content = str(thread.sent[0]["content"])
    assert content.startswith("Crisis case update: case-1")
    assert "Nuevo caso de crisis" not in content
    assert "view" not in thread.sent[0]
    assert "@bot ampliar-historial-dm" not in content
    assert "@bot cerrar-caso" not in content
    assert "Actualización" in content


async def test_create_thread_missing_teacher_crisis_channel_returns_stable_failure() -> None:
    client = FakeDiscordClient()
    client.fetch_channel_error = _discord_not_found()
    gateway = _gateway(client=client)

    result = await gateway.create_thread(_package())

    assert result == GatewayFailed(reason="channel_not_found")
    assert client.fetch_channel_calls == [1004]


async def test_update_thread_sends_to_existing_thread() -> None:
    guild = FakeGuild(members={42: FakeGuildMember(member_id=42, nick="Lucas QA")})
    thread = FakeThread(thread_id=9001)
    client = FakeDiscordClient()
    client.channels[9001] = thread
    client.channels[1004] = FakeParentChannel(guild=guild)
    gateway = _gateway(client=client)

    result = await gateway.update_thread(
        thread_ref=CrisisThreadRef("9001"),
        package=_package(trigger_message="Actualización"),
    )

    assert result == CrisisThreadUpdated(thread_ref=CrisisThreadRef("9001"))
    content = str(thread.sent[0]["content"])
    assert content.startswith("Crisis case update: case-1")
    assert "Estudiante: <@42> (Lucas QA) — ID: 42" in content
    assert "Actualización" in content


async def test_update_thread_not_found_does_not_recreate() -> None:
    client = FakeDiscordClient()
    client.fetch_channel_error = _discord_not_found()
    gateway = _gateway(client=client)

    result = await gateway.update_thread(
        thread_ref=CrisisThreadRef("9001"),
        package=_package(trigger_message="Actualización"),
    )

    assert result == CrisisThreadNotFound(thread_ref=CrisisThreadRef("9001"))
    assert client.fetch_channel_calls == [9001]


async def test_publish_case_closed_notice_posts_confirmation() -> None:
    thread = FakeThread(thread_id=9001)
    client = FakeDiscordClient()
    client.channels[9001] = thread
    gateway = _gateway(client=client)
    hold_until = NOW + timedelta(days=7)

    result = await gateway.publish_case_closed_notice(
        thread_ref=CrisisThreadRef("9001"),
        case_id=CASE_ID,
        closed_by_user_id=UserId("teacher-1"),
        safety_hold_until=hold_until,
    )

    assert result == CrisisThreadUpdated(thread_ref=CrisisThreadRef("9001"))
    content = str(thread.sent[0]["content"])
    assert "cerrado correctamente" in content
    assert "case-1" in content
    assert "<@teacher-1>" in content
    assert "<t:1784030400:F> (<t:1784030400:R>)" in content
    assert thread.sent[0]["allowed_mentions"].users is True


async def test_fetch_dm_history_returns_student_and_bot_messages() -> None:
    dm_channel = FakeDmChannel(
        messages=(
            FakeMessage(
                content="hola",
                created_at=NOW,
                author=FakeAuthor(author_id=42, bot=False),
            ),
            FakeMessage(
                content="respuesta",
                created_at=NOW,
                author=FakeAuthor(author_id=999, bot=True),
            ),
        ),
    )
    client = FakeDiscordClient()
    client.users[42] = FakeUser(dm_channel)
    gateway = _gateway(client=client)

    result = await gateway.fetch_dm_history(user_id=USER, subject_id=SUBJECT)

    assert isinstance(result, CrisisDmHistoryFetched)
    assert [message.author_label for message in result.messages] == ["student", "bot"]
    assert [message.content for message in result.messages] == ["hola", "respuesta"]
    assert dm_channel.history_calls == [{"limit": None, "oldest_first": True}]


async def test_fetch_dm_history_empty_is_valid() -> None:
    dm_channel = FakeDmChannel(messages=())
    client = FakeDiscordClient()
    client.users[42] = FakeUser(dm_channel)
    gateway = _gateway(client=client)

    result = await gateway.fetch_dm_history(user_id=USER, subject_id=SUBJECT)

    assert result == CrisisDmHistoryFetched(messages=())


async def test_fetch_dm_history_failure_returns_stable_reason() -> None:
    client = FakeDiscordClient()
    client.fetch_user_error = _discord_not_found()
    gateway = _gateway(client=client)

    result = await gateway.fetch_dm_history(user_id=USER, subject_id=SUBJECT)

    assert result == GatewayFailed(reason="dm_user_not_found")
    assert client.fetch_user_calls == [42]


async def test_long_transcript_expansion_is_sent_as_text_attachment() -> None:
    thread = FakeThread()
    client = FakeDiscordClient()
    client.channels[9001] = thread
    gateway = _gateway(client=client, max_inline_transcript_chars=60)

    result = await gateway.publish_transcript_expansion(
        thread_ref=CrisisThreadRef("9001"),
        expansion=CrisisTranscriptExpansion(
            case_id=CASE_ID,
            subject_id=SUBJECT,
            user_id=USER,
            requested_by_user_id=UserId("teacher-1"),
            requested_at=NOW,
            messages=tuple(
                FakeMessageLike(content=f"mensaje {index}", occurred_at=NOW) for index in range(10)
            ),
        ),
    )

    assert result == CrisisTranscriptExpansionPublished(message_count=10)
    assert thread.sent[0]["content"] == "Historial DM adjunto para crisis case-1."
    assert thread.sent[0]["file"].filename == "crisis-case-1-dm-history.txt"


async def test_publish_transcript_expansion_maps_permission_error() -> None:
    thread = FakeThread(send_error=_discord_forbidden())
    client = FakeDiscordClient()
    client.channels[9001] = thread
    gateway = _gateway(client=client)

    result = await gateway.publish_transcript_expansion(
        thread_ref=CrisisThreadRef("9001"),
        expansion=CrisisTranscriptExpansion(
            case_id=CASE_ID,
            subject_id=SUBJECT,
            user_id=USER,
            requested_by_user_id=UserId("teacher-1"),
            requested_at=NOW,
            messages=(),
        ),
    )

    assert result == GatewayFailed(reason="discord_permission_denied")


def _gateway(
    *,
    client: FakeDiscordClient,
    max_inline_transcript_chars: int = 1900,
) -> DiscordCrisisThreadGateway:
    return DiscordCrisisThreadGateway(
        client=client,
        subject_registry=InMemorySubjectRegistry(registrations={SUBJECT: _registration()}),
        max_inline_transcript_chars=max_inline_transcript_chars,
    )


class FakeMessageLike:
    def __init__(self, *, content: str, occurred_at: datetime) -> None:
        self.content = content
        self.occurred_at = occurred_at
        self.author_label = "student"


def _package(*, trigger_message: str = "No puedo seguir") -> CrisisPackage:
    return CrisisPackage(
        case_id=CASE_ID,
        subject_id=SUBJECT,
        user_id=USER,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        origin_visibility=OriginVisibility.DM,
        occurred_at=NOW,
        trigger_message=trigger_message,
        bot_response="Estoy acá.",
        session_transcript="student: No puedo seguir\nbot: Estoy acá.",
    )


class _DiscordResponse:
    def __init__(self, *, status: int, reason: str) -> None:
        self.status = status
        self.reason = reason


def _discord_not_found() -> discord.NotFound:
    return discord.NotFound(_DiscordResponse(status=404, reason="Not Found"), "not found")


def _discord_forbidden() -> discord.Forbidden:
    return discord.Forbidden(_DiscordResponse(status=403, reason="Forbidden"), "forbidden")


def _registration() -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=SUBJECT,
        display_name=SubjectDisplayName("Math"),
        guild_id=GuildId("9001"),
        student_public_channel_id=DiscordChannelId("1001"),
        teacher_material_channel_id=DiscordChannelId("1002"),
        teacher_digest_channel_id=DiscordChannelId("1003"),
        teacher_crisis_channel_id=DiscordChannelId("1004"),
        student_role_id=DiscordRoleId("2001"),
        teacher_role_id=DiscordRoleId("2002"),
        assistant_role_id=DiscordRoleId("2003"),
        course_timezone="UTC",
        quiet_hours_start=time(2, 0),
        quiet_hours_end=time(10, 0),
        digest_day=0,
        digest_hour=14,
    )
