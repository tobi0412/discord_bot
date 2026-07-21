"""Behavior tests for dynamic subject provisioning."""

from __future__ import annotations

from discord_bot.application.subject_provisioning import SubjectProvisioningService
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.domain.subject import (
    GuildProvisioningBlocked,
    GuildProvisioningResult,
    GuildSubjectInfrastructure,
    SubjectProvisioningAlreadyExists,
    SubjectProvisioningCreated,
)
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher
from tests.fakes.subject_registry import make_subject_registration

DEFAULT_GUILD = GuildId("guild-1")


async def test_fresh_guild_provisioning_persists_complete_subject_registration() -> None:
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            _infrastructure(guild_name="Sistemas Multiagente")
        ),
        outbound_dispatcher=FakeOutboundDispatcher(),
    )

    result = await service.provision_guild(guild_id=GuildId("guild-1"))

    assert isinstance(result, SubjectProvisioningCreated)
    registration = result.registration
    assert registration.subject_id == SubjectId("sistemas-multiagente")
    assert registration.display_name == "Sistemas Multiagente"
    assert registration.guild_id == GuildId("guild-1")
    assert registration.student_public_channel_id == DiscordChannelId("student-public")
    assert registration.teacher_material_channel_id == DiscordChannelId("teacher-material")
    assert registration.teacher_digest_channel_id == DiscordChannelId("teacher-digest")
    assert registration.teacher_crisis_channel_id == DiscordChannelId("teacher-crisis")
    assert registration.student_role_id == DiscordRoleId("student-role")
    assert registration.teacher_role_id == DiscordRoleId("teacher-role")
    assert registration.assistant_role_id == DiscordRoleId("assistant-role")
    assert await registry.subject_for_guild(GuildId("guild-1")) == registration.subject_id


async def test_existing_guild_is_idempotent_and_resyncs_discord_surfaces() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    gateway = FakeGuildProvisioningGateway(_infrastructure())
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=gateway,
        outbound_dispatcher=FakeOutboundDispatcher(),
    )

    result = await service.provision_guild(guild_id=GuildId("guild-1"))

    assert result == SubjectProvisioningAlreadyExists(registration=registration)
    assert gateway.calls == [GuildId("guild-1")]
    assert await registry.list_subject_registrations() == (registration,)


async def test_missing_discord_permissions_return_blocked_without_registry_write() -> None:
    registry = InMemorySubjectRegistry()
    blocked = GuildProvisioningBlocked(guild_id=GuildId("guild-1"), reason="missing_permissions")
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(blocked),
        outbound_dispatcher=FakeOutboundDispatcher(),
    )

    result = await service.provision_guild(guild_id=GuildId("guild-1"))

    assert result == blocked
    assert await registry.list_subject_registrations() == ()


async def test_subject_id_collision_adds_guild_suffix() -> None:
    existing = make_subject_registration(
        subject_id=SubjectId("sistemas-multiagente"),
        guild_id=GuildId("guild-old"),
    )
    registry = InMemorySubjectRegistry(registrations={existing.subject_id: existing})
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            _infrastructure(guild_id=GuildId("123456789"))
        ),
        outbound_dispatcher=FakeOutboundDispatcher(),
    )

    result = await service.provision_guild(guild_id=GuildId("123456789"))

    assert isinstance(result, SubjectProvisioningCreated)
    assert result.registration.subject_id == SubjectId("sistemas-multiagente-456789")


async def test_subject_id_slug_removes_accents() -> None:
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            _infrastructure(guild_name="Matemática Aplicada")
        ),
        outbound_dispatcher=FakeOutboundDispatcher(),
    )

    result = await service.provision_guild(guild_id=GuildId("guild-1"))

    assert isinstance(result, SubjectProvisioningCreated)
    assert result.registration.subject_id == SubjectId("matematica-aplicada")


async def test_on_guild_joined_dispatches_setup_note_when_provisioning_is_blocked() -> None:
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=InMemorySubjectRegistry(),
        subject_registration_writer=InMemorySubjectRegistry(),
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(
                guild_id=GuildId("123"),
                reason="missing_permissions",
                setup_channel_id="10",
                body="faltan permisos",
            )
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("123")

    assert len(dispatcher.publishes) == 1
    publish = dispatcher.publishes[0]
    assert publish.body == "faltan permisos"
    assert publish.publish_target.channel_id == "10"
    assert publish.subject_id is None


async def test_on_guild_joined_skips_dispatch_without_setup_channel() -> None:
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=InMemorySubjectRegistry(),
        subject_registration_writer=InMemorySubjectRegistry(),
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(
                guild_id=GuildId("123"),
                reason="missing_permissions",
            )
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("123")

    assert dispatcher.publishes == []


async def test_on_guild_joined_dms_owner_after_fresh_provisioning() -> None:
    dispatcher = FakeOutboundDispatcher()
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            _infrastructure(guild_name="Sistemas Multiagente")
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    publish = dispatcher.publishes[0]
    assert publish.publish_target == PublishTarget.dm()
    assert publish.user_id == UserId("owner-9")
    assert "Sistemas Multiagente" in publish.body
    assert "/ayuda" in publish.body


async def test_on_guild_joined_dms_owner_when_registration_already_exists() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].publish_target == PublishTarget.dm()
    assert str(registration.display_name) in dispatcher.publishes[0].body


async def test_on_guild_joined_without_owner_skips_welcome_dm() -> None:
    dispatcher = FakeOutboundDispatcher()
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1")

    assert dispatcher.publishes == []


async def test_blocked_provisioning_sends_setup_note_not_welcome_dm() -> None:
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=InMemorySubjectRegistry(),
        subject_registration_writer=InMemorySubjectRegistry(),
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(
                guild_id=GuildId("123"),
                reason="missing_permissions",
                setup_channel_id="10",
            )
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("123", "owner-9")

    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].publish_target.channel_id == "10"


async def test_welcome_dm_failure_does_not_raise() -> None:
    dispatcher = FakeOutboundDispatcher(fail_reason="dm_blocked_or_forbidden")
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1


async def test_sync_guild_surfaces_never_dispatches() -> None:
    dispatcher = FakeOutboundDispatcher()
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.sync_guild_surfaces("guild-1")

    assert dispatcher.publishes == []


async def test_blocked_resync_reason_is_recorded_on_already_exists() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(guild_id=GuildId("guild-1"), reason="channel_inaccessible")
        ),
        outbound_dispatcher=FakeOutboundDispatcher(),
    )

    result = await service.provision_guild(guild_id=GuildId("guild-1"))

    assert result == SubjectProvisioningAlreadyExists(
        registration=registration,
        resync_blocked_reason="channel_inaccessible",
    )


async def test_on_guild_joined_appends_resync_warning_to_welcome_dm() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(guild_id=GuildId("guild-1"), reason="channel_inaccessible")
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    body = dispatcher.publishes[0].body
    assert "Gracias por invitarme" in body
    assert "Atención" in body
    assert "<#math-teacher-material>" in body
    assert "<#math-teacher-digest>" in body
    assert "<#math-teacher-crisis>" in body


async def test_on_guild_joined_role_hierarchy_warning_reaches_the_dm() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(guild_id=GuildId("guild-1"), reason="role_hierarchy")
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    body = dispatcher.publishes[0].body
    assert "Atención" in body
    assert "Estudiante" in body
    assert "Docente" in body
    assert "Ayudante" in body


async def test_sync_guild_surfaces_blocked_resync_stays_silent() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(guild_id=GuildId("guild-1"), reason="channel_inaccessible")
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.sync_guild_surfaces("guild-1")

    assert dispatcher.publishes == []


async def test_on_guild_joined_healthy_resync_omits_warning() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    assert "Atención" not in dispatcher.publishes[0].body


async def test_fresh_provisioning_welcome_dm_has_no_warning() -> None:
    dispatcher = FakeOutboundDispatcher()
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    assert "Atención" not in dispatcher.publishes[0].body


def _infrastructure(
    *,
    guild_id: GuildId = DEFAULT_GUILD,
    guild_name: str = "Sistemas Multiagente",
) -> GuildSubjectInfrastructure:
    return GuildSubjectInfrastructure(
        guild_id=guild_id,
        guild_name=guild_name,
        student_public_channel_id=DiscordChannelId("student-public"),
        teacher_material_channel_id=DiscordChannelId("teacher-material"),
        teacher_digest_channel_id=DiscordChannelId("teacher-digest"),
        teacher_crisis_channel_id=DiscordChannelId("teacher-crisis"),
        student_role_id=DiscordRoleId("student-role"),
        teacher_role_id=DiscordRoleId("teacher-role"),
        assistant_role_id=DiscordRoleId("assistant-role"),
    )


class FakeGuildProvisioningGateway:
    def __init__(self, result: GuildProvisioningResult) -> None:
        self._result = result
        self.calls: list[GuildId] = []

    async def provision_guild(self, guild_id: GuildId) -> GuildProvisioningResult:
        self.calls.append(guild_id)
        return self._result
