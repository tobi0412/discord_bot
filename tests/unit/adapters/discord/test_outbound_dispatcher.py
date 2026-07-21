"""Unit tests for the Discord OutboundDispatcher adapter."""

from __future__ import annotations

from datetime import time

import discord

from discord_bot.adapters.discord.discord_message_split import DISCORD_MESSAGE_LIMIT
from discord_bot.adapters.discord.outbound_dispatcher import DiscordOutboundDispatcher
from discord_bot.domain.models import (
    AssistanceMode,
    DiscordChannelId,
    DiscordRoleId,
    DiscordSurface,
    GuildId,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundAttachmentSpec,
    OutboundDeliveryOptions,
    OutboundDispatchDelivered,
    OutboundDispatchFailed,
    OutboundDispatchRequest,
    OutboundDispatchUnavailable,
    OutboundEditTarget,
    OutboundEmbed,
    OutboundEmbedField,
    OutboundSelectMenu,
    OutboundSelectOption,
    PublishTarget,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry


class FakeTextChannel:
    def __init__(
        self,
        *,
        send_error: Exception | None = None,
        fail_when_reference: Exception | None = None,
    ) -> None:
        self.sent: list[str] = []
        self.send_calls: list[dict[str, object]] = []
        self.send_error = send_error
        self.fail_when_reference = fail_when_reference

    async def send(self, content: str = "", **kwargs: object) -> object:
        if self.fail_when_reference is not None and kwargs.get("reference") is not None:
            raise self.fail_when_reference
        if self.send_error is not None:
            raise self.send_error
        self.sent.append(content)
        self.send_calls.append({"content": content, **kwargs})
        return object()


class FakeUser:
    def __init__(self, dm_channel: FakeTextChannel) -> None:
        self.dm_channel = dm_channel
        self.create_dm_calls = 0

    async def create_dm(self) -> FakeTextChannel:
        self.create_dm_calls += 1
        return self.dm_channel


class FakeDiscordClient:
    def __init__(self, *, ready: bool = True) -> None:
        self.ready = ready
        self.channels: dict[int, FakeTextChannel] = {}
        self.fetched_channels: dict[int, FakeTextChannel] = {}
        self.fetch_channel_calls: list[int] = []
        self.users: dict[int, FakeUser] = {}
        self.fetched_users: dict[int, FakeUser] = {}
        self.fetch_user_calls: list[int] = []
        self.interactions: dict[int, FakeInteraction] = {}
        self.fetch_channel_error: Exception | None = None
        self.fetch_user_error: Exception | None = None

    def is_ready(self) -> bool:
        return self.ready

    def get_channel(self, channel_id: int) -> FakeTextChannel | None:
        return self.channels.get(channel_id)

    async def fetch_channel(self, channel_id: int) -> FakeTextChannel | None:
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

    def get_interaction(self, interaction_id: int) -> FakeInteraction | None:
        return self.interactions.get(interaction_id)


class FakeInteractionResponse:
    def __init__(
        self,
        *,
        fail_times: int = 0,
        edit_error: Exception | None = None,
    ) -> None:
        self.edit_calls: list[dict[str, object]] = []
        self._fail_times = fail_times
        self.edit_error = edit_error
        self._attempts = 0

    async def edit_message(
        self,
        *,
        content: str,
        embed: object | None = None,
    ) -> object:
        self._attempts += 1
        if self._attempts <= self._fail_times and self.edit_error is not None:
            raise self.edit_error
        self.edit_calls.append({"content": content, "embed": embed})
        return object()


class FakeInteraction:
    def __init__(
        self,
        *,
        fail_times: int = 0,
        edit_error: Exception | None = None,
    ) -> None:
        self.response = FakeInteractionResponse(
            fail_times=fail_times,
            edit_error=edit_error,
        )


async def test_registered_surface_delivers_to_cached_channel() -> None:
    channel = FakeTextChannel()
    client = FakeDiscordClient()
    client.channels[1001] = channel
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_surface_request())

    assert result == OutboundDispatchDelivered()
    assert channel.sent == ["Hola desde A2"]
    assert client.fetch_channel_calls == []


async def test_registered_surface_splits_body_longer_than_discord_limit() -> None:
    channel = FakeTextChannel()
    client = FakeDiscordClient()
    client.channels[1001] = channel
    dispatcher = _dispatcher(client=client)
    body = ("p" * 1500) + "\n\n" + ("q" * 1500)

    result = await dispatcher.dispatch(_surface_request(body=body))

    assert result == OutboundDispatchDelivered()
    assert channel.sent == ["p" * 1500, "q" * 1500]
    assert all(len(chunk) <= DISCORD_MESSAGE_LIMIT for chunk in channel.sent)


async def test_registered_surface_uses_fetch_when_channel_not_cached() -> None:
    channel = FakeTextChannel()
    client = FakeDiscordClient()
    client.fetched_channels[1001] = channel
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_surface_request(body="Fetched"))

    assert result == OutboundDispatchDelivered()
    assert channel.sent == ["Fetched"]
    assert client.fetch_channel_calls == [1001]


async def test_registered_surface_missing_registration_fails() -> None:
    client = FakeDiscordClient()
    dispatcher = DiscordOutboundDispatcher(
        client=client,
        subject_registry=InMemorySubjectRegistry(registrations={}),
    )

    result = await dispatcher.dispatch(_surface_request())

    assert result == OutboundDispatchFailed(reason="subject_registration_missing")


async def test_registered_surface_invalid_channel_id_fails_without_fetch() -> None:
    client = FakeDiscordClient()
    dispatcher = _dispatcher(
        client=client,
        registration=_registration(
            subject_id=SubjectId("math"),
            student_public_channel_id=DiscordChannelId("not-a-snowflake"),
        ),
    )

    result = await dispatcher.dispatch(_surface_request())

    assert result == OutboundDispatchFailed(reason="invalid_discord_id")
    assert client.fetch_channel_calls == []


async def test_registered_surface_empty_channel_id_is_missing_surface() -> None:
    client = FakeDiscordClient()
    dispatcher = _dispatcher(
        client=client,
        registration=_registration(
            subject_id=SubjectId("math"),
            student_public_channel_id=DiscordChannelId(""),
        ),
    )

    result = await dispatcher.dispatch(_surface_request())

    assert result == OutboundDispatchFailed(reason="surface_channel_missing")


async def test_registered_surface_fetch_not_found_returns_channel_not_found() -> None:
    client = FakeDiscordClient()
    client.fetch_channel_error = _discord_not_found()
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_surface_request())

    assert result == OutboundDispatchFailed(reason="channel_not_found")
    assert client.fetch_channel_calls == [1001]


async def test_registered_surface_fetch_http_error_returns_stable_failure() -> None:
    client = FakeDiscordClient()
    client.fetch_channel_error = _discord_http_error()
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_surface_request())

    assert result == OutboundDispatchFailed(reason="discord_http_error")


async def test_registered_surface_forbidden_send_returns_permission_failure() -> None:
    client = FakeDiscordClient()
    client.channels[1001] = FakeTextChannel(send_error=_discord_forbidden())
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_surface_request())

    assert result == OutboundDispatchFailed(reason="discord_permission_denied")


async def test_registered_surface_unexpected_sdk_error_returns_stable_failure() -> None:
    client = FakeDiscordClient()
    client.channels[1001] = FakeTextChannel(send_error=RuntimeError("socket broke"))
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_surface_request())

    assert result == OutboundDispatchFailed(reason="discord_unexpected_error")


async def test_registered_surface_without_subject_id_fails_closed() -> None:
    dispatcher = _dispatcher(client=FakeDiscordClient())

    result = await dispatcher.dispatch(
        OutboundDispatchRequest(
            body="No subject",
            assistance_mode=AssistanceMode.NORMAL,
            publish_target=PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC),
            subject_id=None,
            user_id=UserId("42"),
        )
    )

    assert result == OutboundDispatchFailed(reason="subject_id_required")


async def test_not_ready_client_returns_unavailable_without_fetching() -> None:
    client = FakeDiscordClient(ready=False)
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_surface_request())

    assert result == OutboundDispatchUnavailable()
    assert client.fetch_channel_calls == []


async def test_dm_delivers_to_cached_user_dm_channel() -> None:
    dm_channel = FakeTextChannel()
    user = FakeUser(dm_channel)
    client = FakeDiscordClient()
    client.users[42] = user
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_dm_request(body="DM follow-up"))

    assert result == OutboundDispatchDelivered()
    assert user.create_dm_calls == 1
    assert dm_channel.sent == ["DM follow-up"]
    assert client.fetch_user_calls == []


async def test_dm_uses_fetch_when_user_not_cached() -> None:
    dm_channel = FakeTextChannel()
    user = FakeUser(dm_channel)
    client = FakeDiscordClient()
    client.fetched_users[42] = user
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_dm_request())

    assert result == OutboundDispatchDelivered()
    assert client.fetch_user_calls == [42]


async def test_dm_forbidden_send_returns_blocked_or_forbidden_failure() -> None:
    dm_channel = FakeTextChannel(send_error=_discord_forbidden())
    user = FakeUser(dm_channel)
    client = FakeDiscordClient()
    client.users[42] = user
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_dm_request())

    assert result == OutboundDispatchFailed(reason="dm_blocked_or_forbidden")


async def test_dm_missing_user_returns_stable_failure() -> None:
    client = FakeDiscordClient()
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_dm_request())

    assert result == OutboundDispatchFailed(reason="dm_user_not_found")


async def test_dm_invalid_user_id_returns_stable_failure() -> None:
    client = FakeDiscordClient()
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_dm_request(user_id=UserId("not-numeric")))

    assert result == OutboundDispatchFailed(reason="invalid_discord_id")
    assert client.fetch_user_calls == []


async def test_surface_send_with_reply_reference_passes_message_reference() -> None:
    channel = FakeTextChannel()
    client = FakeDiscordClient()
    client.channels[1001] = channel
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(
        _surface_request(
            body="Respuesta en hilo",
            delivery_options=OutboundDeliveryOptions(reply_to_message_id="9001"),
        )
    )

    assert result == OutboundDispatchDelivered()
    assert channel.sent == ["Respuesta en hilo"]
    assert len(channel.send_calls) == 1
    reference = channel.send_calls[0]["reference"]
    assert reference is not None
    assert reference.message_id == 9001
    assert reference.channel_id == 1001


async def test_surface_send_with_invalid_reply_id_publishes_without_reference() -> None:
    channel = FakeTextChannel()
    client = FakeDiscordClient()
    client.channels[1001] = channel
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(
        _surface_request(
            body="Sin referencia",
            delivery_options=OutboundDeliveryOptions(reply_to_message_id="not-a-snowflake"),
        )
    )

    assert result == OutboundDispatchDelivered()
    assert channel.sent == ["Sin referencia"]
    assert len(channel.send_calls) == 1
    assert "reference" not in channel.send_calls[0]


async def test_surface_send_retries_without_reference_when_reply_target_fails() -> None:
    channel = FakeTextChannel(fail_when_reference=_discord_not_found())
    client = FakeDiscordClient()
    client.channels[1001] = channel
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(
        _surface_request(
            body="Fallback sin reply",
            delivery_options=OutboundDeliveryOptions(reply_to_message_id="9001"),
        )
    )

    assert result == OutboundDispatchDelivered()
    assert channel.sent == ["Fallback sin reply"]
    assert len(channel.send_calls) == 1
    assert "reference" not in channel.send_calls[0]


async def test_edit_target_non_editable_interaction_returns_stable_failure() -> None:
    client = FakeDiscordClient()
    client.interactions[5001] = object()
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(
        _surface_request(
            delivery_options=OutboundDeliveryOptions(
                edit_target=OutboundEditTarget(interaction_id="5001"),
            ),
        )
    )

    assert result == OutboundDispatchFailed(reason="interaction_not_editable")


async def test_surface_send_with_embed_passes_discord_embed() -> None:
    channel = FakeTextChannel()
    client = FakeDiscordClient()
    client.channels[1001] = channel
    dispatcher = _dispatcher(client=client)
    embed = OutboundEmbed(
        title="Resumen",
        description="Puntos clave",
        fields=(OutboundEmbedField(name="Paso 1", value="Leer enunciado"),),
    )

    result = await dispatcher.dispatch(
        _surface_request(
            body="",
            delivery_options=OutboundDeliveryOptions(embed=embed),
        )
    )

    assert result == OutboundDispatchDelivered()
    assert channel.sent == [""]
    assert len(channel.send_calls) == 1
    sent_embed = channel.send_calls[0]["embed"]
    assert sent_embed is not None
    assert sent_embed.title == "Resumen"
    assert sent_embed.description == "Puntos clave"
    assert len(sent_embed.fields) == 1
    assert sent_embed.fields[0].name == "Paso 1"
    assert sent_embed.fields[0].value == "Leer enunciado"


async def test_surface_send_with_embed_footer_passes_discord_footer() -> None:
    channel = FakeTextChannel()
    client = FakeDiscordClient()
    client.channels[1001] = channel
    dispatcher = _dispatcher(client=client)
    embed = OutboundEmbed(title="Resumen", footer="Moderación: 1 mensaje excluido")

    result = await dispatcher.dispatch(
        _surface_request(
            body="",
            delivery_options=OutboundDeliveryOptions(embed=embed),
        )
    )

    assert result == OutboundDispatchDelivered()
    sent_embed = channel.send_calls[0]["embed"]
    assert sent_embed is not None
    assert sent_embed.footer.text == "Moderación: 1 mensaje excluido"


async def test_dm_send_with_select_menu_passes_discord_view() -> None:
    channel = FakeTextChannel()
    user = FakeUser(channel)
    client = FakeDiscordClient()
    client.users[42] = user
    dispatcher = _dispatcher(client=client)
    menu = OutboundSelectMenu(
        custom_id="dmsub:v1",
        placeholder="Elegí la materia",
        options=(
            OutboundSelectOption(label="Algebra", value="algebra"),
            OutboundSelectOption(label="Estructuras", value="structures"),
        ),
    )

    result = await dispatcher.dispatch(
        OutboundDispatchRequest(
            body="¿Para qué materia?",
            assistance_mode=AssistanceMode.NORMAL,
            publish_target=PublishTarget.dm(),
            subject_id=None,
            user_id=UserId("42"),
            delivery_options=OutboundDeliveryOptions(components=menu),
        )
    )

    assert result == OutboundDispatchDelivered()
    assert len(channel.send_calls) == 1
    view = channel.send_calls[0]["view"]
    assert view is not None
    assert len(view.children) == 1
    select = view.children[0]
    assert select.custom_id == "dmsub:v1"
    assert [option.value for option in select.options] == ["algebra", "structures"]


async def test_surface_send_with_attachment_spec_returns_stable_rejection() -> None:
    channel = FakeTextChannel()
    client = FakeDiscordClient()
    client.channels[1001] = channel
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(
        _surface_request(
            delivery_options=OutboundDeliveryOptions(
                attachments=(
                    OutboundAttachmentSpec(filename="diagram.png", url="https://example.com/d.png"),
                ),
            ),
        )
    )

    assert result == OutboundDispatchFailed(reason="attachments_not_supported")
    assert channel.sent == []
    assert channel.send_calls == []


async def test_edit_target_updates_cached_interaction_response() -> None:
    interaction = FakeInteraction()
    client = FakeDiscordClient()
    client.interactions[5001] = interaction
    dispatcher = _dispatcher(client=client)
    embed = OutboundEmbed(title="Actualizado")

    result = await dispatcher.dispatch(
        _surface_request(
            body="Respuesta final",
            delivery_options=OutboundDeliveryOptions(
                edit_target=OutboundEditTarget(interaction_id="5001"),
                embed=embed,
            ),
        )
    )

    assert result == OutboundDispatchDelivered()
    assert len(interaction.response.edit_calls) == 1
    assert interaction.response.edit_calls[0]["content"] == "Respuesta final"
    sent_embed = interaction.response.edit_calls[0]["embed"]
    assert sent_embed is not None
    assert sent_embed.title == "Actualizado"


async def test_edit_target_missing_interaction_returns_stable_failure() -> None:
    client = FakeDiscordClient()
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(
        _surface_request(
            delivery_options=OutboundDeliveryOptions(
                edit_target=OutboundEditTarget(interaction_id="5001"),
            ),
        )
    )

    assert result == OutboundDispatchFailed(reason="interaction_not_found")


async def test_edit_target_invalid_interaction_id_returns_stable_failure() -> None:
    client = FakeDiscordClient()
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(
        _surface_request(
            delivery_options=OutboundDeliveryOptions(
                edit_target=OutboundEditTarget(interaction_id="not-a-snowflake"),
            ),
        )
    )

    assert result == OutboundDispatchFailed(reason="invalid_edit_target")


async def test_dm_fetch_not_found_returns_user_not_found() -> None:
    client = FakeDiscordClient()
    client.fetch_user_error = _discord_not_found()
    dispatcher = _dispatcher(client=client)

    result = await dispatcher.dispatch(_dm_request())

    assert result == OutboundDispatchFailed(reason="dm_user_not_found")
    assert client.fetch_user_calls == [42]


def _dispatcher(
    *,
    client: FakeDiscordClient,
    registration: SubjectRegistration | None = None,
) -> DiscordOutboundDispatcher:
    return DiscordOutboundDispatcher(
        client=client,
        subject_registry=InMemorySubjectRegistry(
            registrations={
                SubjectId("math"): (
                    _registration(subject_id=SubjectId("math"))
                    if registration is None
                    else registration
                ),
            },
        ),
    )


def _surface_request(
    *,
    body: str = "Hola desde A2",
    delivery_options: OutboundDeliveryOptions | None = None,
) -> OutboundDispatchRequest:
    return OutboundDispatchRequest(
        body=body,
        assistance_mode=AssistanceMode.NORMAL,
        publish_target=PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC),
        subject_id=SubjectId("math"),
        user_id=UserId("42"),
        delivery_options=delivery_options,
    )


def _dm_request(
    *,
    body: str = "Hola por DM",
    user_id: UserId | None = None,
) -> OutboundDispatchRequest:
    return OutboundDispatchRequest(
        body=body,
        assistance_mode=AssistanceMode.NORMAL,
        publish_target=PublishTarget.dm(),
        subject_id=SubjectId("math"),
        user_id=UserId("42") if user_id is None else user_id,
    )


class _DiscordResponse:
    def __init__(self, *, status: int, reason: str) -> None:
        self.status = status
        self.reason = reason


def _discord_forbidden() -> discord.Forbidden:
    return discord.Forbidden(
        _DiscordResponse(status=403, reason="Forbidden"),
        "forbidden",
    )


def _discord_not_found() -> discord.NotFound:
    return discord.NotFound(
        _DiscordResponse(status=404, reason="Not Found"),
        "not found",
    )


def _discord_http_error(
    *,
    status: int = 500,
    reason: str = "Server Error",
) -> discord.HTTPException:
    return discord.HTTPException(
        _DiscordResponse(status=status, reason=reason),
        reason.lower(),
    )


def _registration(
    *,
    subject_id: SubjectId,
    student_public_channel_id: DiscordChannelId | None = None,
) -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=subject_id,
        display_name=SubjectDisplayName(str(subject_id).title()),
        guild_id=GuildId("9001"),
        student_public_channel_id=(
            DiscordChannelId("1001")
            if student_public_channel_id is None
            else student_public_channel_id
        ),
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
