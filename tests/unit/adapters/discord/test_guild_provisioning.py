"""Unit tests for dynamic Discord guild provisioning."""

from __future__ import annotations

from types import SimpleNamespace

import discord

from discord_bot.adapters.discord.guild_provisioning import (
    ASSISTANT_ROLE_NAME,
    GENERAL_CHANNEL_NAME,
    STUDENT_PUBLIC_CHANNEL_GUIDANCE,
    STUDENT_PUBLIC_CHANNEL_NAME,
    STUDENT_ROLE_NAME,
    TEACHER_CRISIS_CHANNEL_GUIDANCE,
    TEACHER_CRISIS_CHANNEL_NAME,
    TEACHER_DIGEST_CHANNEL_GUIDANCE,
    TEACHER_DIGEST_CHANNEL_NAME,
    TEACHER_MATERIAL_CHANNEL_GUIDANCE,
    TEACHER_MATERIAL_CHANNEL_NAME,
    TEACHER_ROLE_NAME,
    VERIFICATION_CHANNEL_GUIDANCE,
    VERIFICATION_CHANNEL_INSTRUCTION,
    VERIFICATION_CHANNEL_NAME,
    VERIFICATION_CHANNEL_TOPIC,
    WELCOME_CHANNEL_GUIDANCE,
    WELCOME_CHANNEL_NAME,
    DiscordGuildProvisioningGateway,
)
from discord_bot.domain.models import GuildId
from discord_bot.domain.subject import (
    GuildProvisioningBlocked,
    GuildSubjectInfrastructure,
)


def _course_channels() -> list[FakeTextChannel]:
    return [
        FakeTextChannel(8, WELCOME_CHANNEL_NAME),
        FakeTextChannel(9, VERIFICATION_CHANNEL_NAME),
        FakeTextChannel(10, STUDENT_PUBLIC_CHANNEL_NAME),
        FakeTextChannel(11, TEACHER_MATERIAL_CHANNEL_NAME),
        FakeTextChannel(12, TEACHER_DIGEST_CHANNEL_NAME),
        FakeTextChannel(13, TEACHER_CRISIS_CHANNEL_NAME),
    ]


def _course_roles() -> list[FakeRole]:
    return [
        FakeRole(1, STUDENT_ROLE_NAME, position=10),
        FakeRole(2, TEACHER_ROLE_NAME, position=20),
        FakeRole(3, ASSISTANT_ROLE_NAME, position=30),
    ]


async def test_existing_channels_and_roles_are_discovered_without_creation() -> None:
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=_course_roles(),
        channels=_course_channels(),
    )
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert result == GuildSubjectInfrastructure(
        guild_id=GuildId("123"),
        guild_name="Sistemas Multiagente",
        student_public_channel_id="10",
        teacher_material_channel_id="11",
        teacher_digest_channel_id="12",
        teacher_crisis_channel_id="13",
        student_role_id="1",
        teacher_role_id="2",
        assistant_role_id="3",
    )
    assert guild.created_roles == []
    assert guild.created_channels == []


async def test_missing_channels_and_roles_are_created() -> None:
    guild = FakeGuild(guild_id=123, name="Sistemas Multiagente")
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    assert [role.name for role in guild.created_roles] == [
        STUDENT_ROLE_NAME,
        TEACHER_ROLE_NAME,
        ASSISTANT_ROLE_NAME,
    ]
    staff_roles = [
        role
        for role in guild.created_roles
        if role.name in {TEACHER_ROLE_NAME, ASSISTANT_ROLE_NAME}
    ]
    assert len(staff_roles) == 2
    for role in staff_roles:
        assert role.permissions.manage_messages is True
    student_role = next(role for role in guild.created_roles if role.name == STUDENT_ROLE_NAME)
    assert student_role.permissions.pin_messages is True
    assert [channel.name for channel in guild.created_channels] == [
        WELCOME_CHANNEL_NAME,
        VERIFICATION_CHANNEL_NAME,
        STUDENT_PUBLIC_CHANNEL_NAME,
        TEACHER_MATERIAL_CHANNEL_NAME,
        TEACHER_DIGEST_CHANNEL_NAME,
        TEACHER_CRISIS_CHANNEL_NAME,
    ]


async def test_all_course_channels_receive_guidance_on_creation() -> None:
    guild = FakeGuild(guild_id=123, name="Sistemas Multiagente")
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    expected = {
        WELCOME_CHANNEL_NAME: WELCOME_CHANNEL_GUIDANCE,
        VERIFICATION_CHANNEL_NAME: VERIFICATION_CHANNEL_GUIDANCE,
        STUDENT_PUBLIC_CHANNEL_NAME: STUDENT_PUBLIC_CHANNEL_GUIDANCE,
        TEACHER_MATERIAL_CHANNEL_NAME: TEACHER_MATERIAL_CHANNEL_GUIDANCE,
        TEACHER_DIGEST_CHANNEL_NAME: TEACHER_DIGEST_CHANNEL_GUIDANCE,
        TEACHER_CRISIS_CHANNEL_NAME: TEACHER_CRISIS_CHANNEL_GUIDANCE,
    }
    for channel in guild.created_channels:
        guidance = expected[channel.name]
        assert channel.topic == guidance.topic
        assert len(channel.sent_messages) == 1
        assert channel.sent_messages[0].content == guidance.instruction
        assert channel.sent_messages[0].pinned is True


async def test_existing_staff_roles_gain_manage_messages_for_slash_visibility() -> None:
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=_course_roles(),
        channels=_course_channels(),
    )
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    await gateway.provision_guild(GuildId("123"))

    teacher_role = next(role for role in guild.roles if role.name == TEACHER_ROLE_NAME)
    assistant_role = next(role for role in guild.roles if role.name == ASSISTANT_ROLE_NAME)
    assert teacher_role.permissions.manage_messages is True
    assert assistant_role.permissions.manage_messages is True


async def test_existing_student_roles_gain_pin_messages_for_slash_visibility() -> None:
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=_course_roles(),
        channels=_course_channels(),
    )
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    await gateway.provision_guild(GuildId("123"))

    student_role = next(role for role in guild.roles if role.name == STUDENT_ROLE_NAME)
    assert student_role.permissions.pin_messages is True


async def test_staff_role_upgrade_skipped_when_bot_lacks_manage_messages() -> None:
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=_course_roles(),
        channels=_course_channels(),
        manage_messages=False,
    )
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    teacher_role = next(role for role in guild.roles if role.name == TEACHER_ROLE_NAME)
    assert teacher_role.permissions.manage_messages is False


async def test_teacher_channels_are_created_private_from_students() -> None:
    """Students must not see teacher surfaces; @everyone is denied view_channel."""
    guild = FakeGuild(guild_id=123, name="Sistemas Multiagente")
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    teacher_role = next(role for role in guild.roles if role.name == TEACHER_ROLE_NAME)
    assistant_role = next(role for role in guild.roles if role.name == ASSISTANT_ROLE_NAME)
    teacher_channel_names = {
        TEACHER_MATERIAL_CHANNEL_NAME,
        TEACHER_DIGEST_CHANNEL_NAME,
        TEACHER_CRISIS_CHANNEL_NAME,
    }
    for channel in guild.created_channels:
        if channel.name not in teacher_channel_names:
            continue
        overwrites = channel.overwrites
        assert overwrites[guild.default_role].view_channel is False
        assert overwrites[teacher_role].view_channel is True
        assert overwrites[assistant_role].view_channel is True
        assert overwrites[guild.me].view_channel is True
        assert guild.default_role in overwrites
        # Estudiante must not get an allow that would reopen teacher surfaces.
        student_role = next(role for role in guild.roles if role.name == STUDENT_ROLE_NAME)
        student_overwrite = overwrites.get(student_role)
        assert student_overwrite is None or student_overwrite.view_channel is not True


async def test_welcome_and_verification_overwrites_for_unverified_members() -> None:
    guild = FakeGuild(guild_id=123, name="Sistemas Multiagente")
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    teacher_role = next(role for role in guild.roles if role.name == TEACHER_ROLE_NAME)
    welcome = next(ch for ch in guild.created_channels if ch.name == WELCOME_CHANNEL_NAME)
    verification = next(ch for ch in guild.created_channels if ch.name == VERIFICATION_CHANNEL_NAME)
    assert welcome.overwrites[guild.default_role].view_channel is True
    assert welcome.overwrites[guild.default_role].send_messages is False
    assert welcome.overwrites[teacher_role].send_messages is True
    assert verification.overwrites[guild.default_role].view_channel is True
    assert verification.overwrites[guild.default_role].send_messages is True
    assert verification.overwrites[guild.me].view_channel is True
    assert verification.topic == VERIFICATION_CHANNEL_TOPIC
    assert len(verification.sent_messages) == 1
    assert verification.sent_messages[0].content == VERIFICATION_CHANNEL_INSTRUCTION
    assert verification.sent_messages[0].pinned is True


async def test_verification_channel_alias_verificacion_is_used() -> None:
    verification = FakeTextChannel(9, "verificacion", topic=None)
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=_course_roles(),
        channels=[
            FakeTextChannel(8, WELCOME_CHANNEL_NAME),
            verification,
            *_course_channels()[2:],
        ],
    )
    verification.guild = guild
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    assert verification.topic == VERIFICATION_CHANNEL_TOPIC
    created_verificacion = [
        channel for channel in guild.created_channels if channel.name.startswith("verific")
    ]
    assert created_verificacion == []


async def test_verification_channel_is_fetched_when_missing_from_cache() -> None:
    verification = FakeTextChannel(9, VERIFICATION_CHANNEL_NAME, topic=None)
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=_course_roles(),
        channels=[],
        fetched_channels=[verification],
    )
    verification.guild = guild
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    assert verification.topic == VERIFICATION_CHANNEL_TOPIC
    assert all(channel.name != VERIFICATION_CHANNEL_NAME for channel in guild.created_channels)


async def test_existing_verification_channel_instruction_is_not_duplicated() -> None:
    verification = FakeTextChannel(
        9,
        VERIFICATION_CHANNEL_NAME,
        topic=VERIFICATION_CHANNEL_TOPIC,
        guild=None,
    )
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=_course_roles(),
        channels=[
            FakeTextChannel(8, WELCOME_CHANNEL_NAME),
            verification,
            *_course_channels()[2:],
        ],
    )
    verification.guild = guild
    verification.pinned_messages.append(
        FakeMessage(
            author=guild.me,
            content=VERIFICATION_CHANNEL_INSTRUCTION,
            pinned=True,
        )
    )
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    assert verification.sent_messages == []


async def test_unpinned_verification_instruction_is_repinned_not_duplicated() -> None:
    verification = FakeTextChannel(
        9,
        VERIFICATION_CHANNEL_NAME,
        topic=VERIFICATION_CHANNEL_TOPIC,
        guild=None,
    )
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=_course_roles(),
        channels=[
            FakeTextChannel(8, WELCOME_CHANNEL_NAME),
            verification,
            *_course_channels()[2:],
        ],
    )
    verification.guild = guild
    existing = FakeMessage(
        author=guild.me,
        content=VERIFICATION_CHANNEL_INSTRUCTION,
        channel=verification,
        pinned=False,
    )
    verification.history_messages = [existing]
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    assert verification.sent_messages == []
    assert existing.pinned is True
    assert existing in verification.pinned_messages


async def test_existing_verification_channel_topic_is_synced() -> None:
    verification = FakeTextChannel(9, VERIFICATION_CHANNEL_NAME, topic="instrucciones viejas")
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=_course_roles(),
        channels=[
            FakeTextChannel(8, WELCOME_CHANNEL_NAME),
            verification,
            *_course_channels()[2:],
        ],
    )
    verification.guild = guild
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    assert verification.topic == VERIFICATION_CHANNEL_TOPIC
    assert len(verification.sent_messages) == 1
    assert verification.sent_messages[0].pinned is True


async def test_student_public_channel_locked_to_estudiante_role() -> None:
    guild = FakeGuild(guild_id=123, name="Sistemas Multiagente")
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    student_role = next(role for role in guild.roles if role.name == STUDENT_ROLE_NAME)
    teacher_role = next(role for role in guild.roles if role.name == TEACHER_ROLE_NAME)
    student_public = next(
        ch for ch in guild.created_channels if ch.name == STUDENT_PUBLIC_CHANNEL_NAME
    )
    assert student_public.overwrites[guild.default_role].view_channel is False
    assert student_public.overwrites[student_role].view_channel is True
    assert student_public.overwrites[teacher_role].view_channel is True
    assert student_public.overwrites[guild.me].view_channel is True


async def test_general_channel_is_deleted_when_present() -> None:
    general = FakeTextChannel(10, GENERAL_CHANNEL_NAME)
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        channels=[general],
    )
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    assert general not in guild.text_channels
    assert general.deleted is True
    assert _find_channel(guild, GENERAL_CHANNEL_NAME) is None


async def test_existing_teacher_channels_are_synced_private_from_students() -> None:
    """Re-provision heals teacher channels that were created without overwrites."""
    teacher_material = FakeTextChannel(11, TEACHER_MATERIAL_CHANNEL_NAME)
    teacher_digest = FakeTextChannel(12, TEACHER_DIGEST_CHANNEL_NAME)
    teacher_crisis = FakeTextChannel(13, TEACHER_CRISIS_CHANNEL_NAME)
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=_course_roles(),
        channels=[
            FakeTextChannel(8, WELCOME_CHANNEL_NAME),
            FakeTextChannel(9, VERIFICATION_CHANNEL_NAME),
            FakeTextChannel(10, STUDENT_PUBLIC_CHANNEL_NAME),
            teacher_material,
            teacher_digest,
            teacher_crisis,
        ],
    )
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    assert guild.created_channels == []
    teacher_role = next(role for role in guild.roles if role.name == TEACHER_ROLE_NAME)
    for channel in (teacher_material, teacher_digest, teacher_crisis):
        assert channel.overwrites[guild.default_role].view_channel is False
        assert channel.overwrites[teacher_role].view_channel is True
        assert channel.overwrites[guild.me].view_channel is True
        # Allows before @everyone deny — avoids admin-only lock if staff grant fails.
        assert channel.permission_targets[-1] is guild.default_role
        assert guild.me in channel.permission_targets[:-1]
        assert teacher_role in channel.permission_targets[:-1]


async def test_setup_note_prefers_bienvenida_over_system_channel() -> None:
    welcome = FakeTextChannel(8, WELCOME_CHANNEL_NAME)
    general = FakeTextChannel(10, GENERAL_CHANNEL_NAME)
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        channels=[welcome, general],
        create_role_error=_discord_forbidden(),
    )
    guild.system_channel = general
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildProvisioningBlocked)
    assert result.setup_channel_id == "8"


async def test_missing_permissions_returns_blocked_with_setup_channel() -> None:
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        channels=[FakeTextChannel(10, "general")],
        create_role_error=_discord_forbidden(),
    )
    guild.system_channel = guild.text_channels[0]
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildProvisioningBlocked)
    assert result.guild_id == GuildId("123")
    assert result.reason == "missing_permissions"
    assert result.setup_channel_id == "10"


async def test_role_above_bot_returns_hierarchy_blocked() -> None:
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        bot_top_position=5,
        roles=[
            FakeRole(1, STUDENT_ROLE_NAME, position=1),
            FakeRole(2, TEACHER_ROLE_NAME, position=10),
            FakeRole(3, ASSISTANT_ROLE_NAME, position=2),
        ],
        channels=[FakeTextChannel(10, "general")],
    )
    guild.system_channel = guild.text_channels[0]
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildProvisioningBlocked)
    assert result.reason == "role_hierarchy"
    assert "por encima" in result.body


async def test_missing_manage_roles_returns_blocked_before_mutations() -> None:
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        manage_roles=False,
        channels=[FakeTextChannel(10, "general")],
    )
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildProvisioningBlocked)
    assert result.reason == "missing_manage_roles"
    assert guild.created_roles == []
    assert guild.created_channels == []


async def test_unavailable_guild_returns_blocked() -> None:
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(None))

    result = await gateway.provision_guild(GuildId("123"))

    assert result == GuildProvisioningBlocked(guild_id=GuildId("123"), reason="guild_not_available")


def _find_channel(guild: FakeGuild, name: str) -> FakeTextChannel | None:
    normalized = name.casefold()
    for channel in guild.text_channels:
        if channel.name.casefold() == normalized:
            return channel
    return None


class FakeGuildClient:
    def __init__(self, guild: FakeGuild | None) -> None:
        self._guild = guild

    def get_guild(self, guild_id: int) -> FakeGuild | None:
        if self._guild is None or self._guild.id != guild_id:
            return None
        return self._guild


class FakeGuild:
    def __init__(
        self,
        *,
        guild_id: int,
        name: str,
        roles: list[FakeRole] | None = None,
        channels: list[FakeTextChannel] | None = None,
        fetched_channels: list[FakeTextChannel] | None = None,
        create_role_error: Exception | None = None,
        create_channel_error: Exception | None = None,
        bot_top_position: int = 100,
        manage_channels: bool = True,
        manage_roles: bool = True,
        manage_messages: bool = True,
        create_public_threads: bool = True,
        pin_messages: bool = True,
    ) -> None:
        self.id = guild_id
        self.name = name
        self.default_role = FakeRole(0, "@everyone", position=0)
        bot_top = FakeRole(1, "Bot", position=bot_top_position)
        self.me = FakeMember(
            999,
            top_role=bot_top,
            manage_channels=manage_channels,
            manage_roles=manage_roles,
            manage_messages=manage_messages,
            create_public_threads=create_public_threads,
            pin_messages=pin_messages,
        )
        self.roles = roles or []
        self.text_channels = channels or []
        for channel in self.text_channels:
            channel.guild = self
        self.fetched_channels = fetched_channels
        self.system_channel: FakeTextChannel | None = None
        self.created_roles: list[FakeRole] = []
        self.created_channels: list[FakeTextChannel] = []
        self._create_role_error = create_role_error
        self._create_channel_error = create_channel_error

    async def create_role(
        self,
        *,
        name: str,
        reason: str,
        permissions: discord.Permissions | None = None,
    ) -> FakeRole:
        del reason
        if self._create_role_error is not None:
            raise self._create_role_error
        # Newly created roles sit below the bot (Discord default for manageable roles).
        role = FakeRole(
            100 + len(self.roles),
            name,
            position=1 + len(self.roles),
            permissions=permissions or discord.Permissions.none(),
        )
        self.roles.append(role)
        self.created_roles.append(role)
        return role

    async def create_text_channel(
        self,
        *,
        name: str,
        reason: str,
        overwrites: dict[object, discord.PermissionOverwrite] | None = None,
        topic: str | None = None,
    ) -> FakeTextChannel:
        del reason
        if self._create_channel_error is not None:
            raise self._create_channel_error
        channel = FakeTextChannel(
            200 + len(self.text_channels),
            name,
            overwrites=overwrites or {},
            guild=self,
            topic=topic,
        )
        self.text_channels.append(channel)
        self.created_channels.append(channel)
        return channel

    async def fetch_channels(self) -> list[FakeTextChannel]:
        if self.fetched_channels is not None:
            for channel in self.fetched_channels:
                channel.guild = self
            return list(self.fetched_channels)
        return list(self.text_channels)


class FakeRole:
    def __init__(
        self,
        role_id: int,
        name: str,
        *,
        position: int = 1,
        permissions: discord.Permissions | None = None,
    ) -> None:
        self.id = role_id
        self.name = name
        self.position = position
        self.permissions = permissions or discord.Permissions.none()

    async def edit(
        self,
        *,
        permissions: discord.Permissions,
        reason: str,
    ) -> FakeRole:
        del reason
        self.permissions = permissions
        return self

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, FakeRole):
            return NotImplemented
        return (self.position, self.id) >= (other.position, other.id)


class FakeMember:
    def __init__(
        self,
        member_id: int,
        *,
        top_role: FakeRole,
        manage_channels: bool = True,
        manage_roles: bool = True,
        manage_messages: bool = True,
        create_public_threads: bool = True,
        pin_messages: bool = True,
    ) -> None:
        self.id = member_id
        self.top_role = top_role
        self.guild_permissions = SimpleNamespace(
            manage_channels=manage_channels,
            manage_roles=manage_roles,
            manage_messages=manage_messages,
            create_public_threads=create_public_threads,
            pin_messages=pin_messages,
        )


class FakeTextChannel:
    def __init__(
        self,
        channel_id: int,
        name: str,
        *,
        overwrites: dict[object, discord.PermissionOverwrite] | None = None,
        guild: FakeGuild | None = None,
        topic: str | None = None,
    ) -> None:
        self.id = channel_id
        self.name = name
        self.overwrites = overwrites or {}
        self.permission_targets: list[object] = []
        self.guild = guild
        self.deleted = False
        self.topic = topic
        self.sent_messages: list[FakeMessage] = []
        self.pinned_messages: list[FakeMessage] = []
        self.history_messages: list[FakeMessage] = []

    async def edit(self, *, topic: str, reason: str) -> FakeTextChannel:
        del reason
        self.topic = topic
        return self

    async def send(self, content: str) -> FakeMessage:
        author = self.guild.me if self.guild is not None else None
        message = FakeMessage(content=content, channel=self, author=author)
        self.sent_messages.append(message)
        return message

    async def pins(self) -> list[FakeMessage]:
        return list(self.pinned_messages)

    def history(self, *, limit: int = 100):
        async def _iterate():
            for message in self.history_messages[:limit]:
                yield message

        return _iterate()

    async def set_permissions(
        self,
        target: object,
        *,
        overwrite: discord.PermissionOverwrite,
        reason: str,
    ) -> None:
        del reason
        self.permission_targets.append(target)
        self.overwrites[target] = overwrite

    async def delete(self, *, reason: str) -> None:
        del reason
        self.deleted = True
        if self.guild is not None and self in self.guild.text_channels:
            self.guild.text_channels.remove(self)


class FakeMessage:
    def __init__(
        self,
        *,
        content: str,
        author: FakeMember | None = None,
        channel: FakeTextChannel | None = None,
        pinned: bool = False,
    ) -> None:
        self.content = content
        self.author = author or FakeMember(999, top_role=FakeRole(1, "Bot"))
        self.channel = channel
        self.pinned = pinned

    async def pin(self, *, reason: str) -> None:
        del reason
        self.pinned = True
        if self.channel is not None:
            self.channel.pinned_messages.append(self)


def _discord_forbidden() -> discord.Forbidden:
    response = SimpleNamespace(status=403, reason="Forbidden")
    return discord.Forbidden(response=response, message="missing permissions")
