"""Discord guild provisioning adapter for dynamic subject onboarding."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Protocol

import discord

from discord_bot.adapters.discord._course_roles import (
    STAFF_SLASH_COMMAND_PERMISSIONS,
    STUDENT_SLASH_COMMAND_PERMISSIONS,
)
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
)
from discord_bot.domain.ports.guild_provisioning import GuildProvisioningGateway
from discord_bot.domain.subject import (
    GuildProvisioningBlocked,
    GuildProvisioningResult,
    GuildSubjectInfrastructure,
)

LOGGER = logging.getLogger(__name__)

STUDENT_PUBLIC_CHANNEL_NAME = "bot-estudiantes"
TEACHER_MATERIAL_CHANNEL_NAME = "bot-material-docente"
TEACHER_DIGEST_CHANNEL_NAME = "bot-feedback-docente"
TEACHER_CRISIS_CHANNEL_NAME = "bot-crisis-docente"

STUDENT_ROLE_NAME = "Estudiante"
TEACHER_ROLE_NAME = "Docente"
ASSISTANT_ROLE_NAME = "Ayudante"


class DiscordGuildClient(Protocol):
    """Discord client shape needed for guild provisioning."""

    def get_guild(self, guild_id: int) -> discord.Guild | None:
        """Return a cached guild by id."""


class DiscordGuildProvisioningGateway(GuildProvisioningGateway):
    """Discover or create the Discord resources required by subject_registry."""

    def __init__(self, client: DiscordGuildClient) -> None:
        self._client = client

    async def provision_guild(self, guild_id: GuildId) -> GuildProvisioningResult:
        try:
            numeric_guild_id = int(str(guild_id))
        except ValueError:
            return GuildProvisioningBlocked(guild_id=guild_id, reason="invalid_guild_id")

        guild = self._client.get_guild(numeric_guild_id)
        if guild is None:
            return GuildProvisioningBlocked(guild_id=guild_id, reason="guild_not_available")

        try:
            _ensure_bot_guild_permissions(guild)
            _warn_if_everyone_breaks_student_slash_isolation(guild)
            student_role = await _ensure_student_role(guild, STUDENT_ROLE_NAME)
            teacher_role = await _ensure_staff_role(guild, TEACHER_ROLE_NAME)
            assistant_role = await _ensure_staff_role(guild, ASSISTANT_ROLE_NAME)
            await _ensure_bot_can_manage_course_roles(
                guild,
                roles=(student_role, teacher_role, assistant_role),
            )
            teacher_overwrites = _teacher_channel_overwrites(
                guild,
                teacher_role=teacher_role,
                assistant_role=assistant_role,
            )
            student_public = await _ensure_text_channel(guild, STUDENT_PUBLIC_CHANNEL_NAME)
            teacher_material = await _ensure_text_channel(
                guild,
                TEACHER_MATERIAL_CHANNEL_NAME,
                overwrites=teacher_overwrites,
            )
            teacher_digest = await _ensure_text_channel(
                guild,
                TEACHER_DIGEST_CHANNEL_NAME,
                overwrites=teacher_overwrites,
            )
            teacher_crisis = await _ensure_text_channel(
                guild,
                TEACHER_CRISIS_CHANNEL_NAME,
                overwrites=teacher_overwrites,
            )
        except _ProvisioningPreconditionBlocked as exc:
            return _blocked(guild=guild, guild_id=guild_id, reason=exc.reason)
        except discord.Forbidden as exc:
            LOGGER.warning(
                "discord provisioning forbidden for guild %s: %s",
                guild_id,
                exc,
            )
            if getattr(exc, "code", None) == 50001:
                reason = "channel_inaccessible"
            else:
                reason = "missing_permissions"
            return _blocked(guild=guild, guild_id=guild_id, reason=reason)
        except discord.HTTPException as exc:
            LOGGER.warning(
                "discord provisioning HTTP error for guild %s: %s",
                guild_id,
                exc,
            )
            return _blocked(guild=guild, guild_id=guild_id, reason="discord_api_error")
        except Exception:
            LOGGER.exception("discord provisioning unexpected error for guild %s", guild_id)
            return _blocked(guild=guild, guild_id=guild_id, reason="unexpected_discord_error")

        return GuildSubjectInfrastructure(
            guild_id=guild_id,
            guild_name=str(guild.name),
            student_public_channel_id=DiscordChannelId(str(student_public.id)),
            teacher_material_channel_id=DiscordChannelId(str(teacher_material.id)),
            teacher_digest_channel_id=DiscordChannelId(str(teacher_digest.id)),
            teacher_crisis_channel_id=DiscordChannelId(str(teacher_crisis.id)),
            student_role_id=DiscordRoleId(str(student_role.id)),
            teacher_role_id=DiscordRoleId(str(teacher_role.id)),
            assistant_role_id=DiscordRoleId(str(assistant_role.id)),
        )


async def _ensure_student_role(guild: discord.Guild, name: str) -> discord.Role:
    """Ensure a student role exists; grant slash visibility perms when the bot can."""
    existing = _find_by_name(guild.roles, name)
    if existing is not None:
        await _try_upgrade_student_role_permissions(guild, existing)
        return existing
    return await _create_student_role(guild, name)


async def _try_upgrade_student_role_permissions(guild: discord.Guild, role: discord.Role) -> None:
    if role.permissions.pin_messages:
        return
    bot_member = guild.me
    if bot_member is None or not bot_member.guild_permissions.pin_messages:
        LOGGER.warning(
            "skipping pin_messages grant for role %s in guild %s: bot lacks Pin Messages",
            role.name,
            guild.id,
        )
        return
    try:
        await role.edit(
            permissions=(role.permissions | STUDENT_SLASH_COMMAND_PERMISSIONS)
            & ~STAFF_SLASH_COMMAND_PERMISSIONS,
            reason="Discord bot subject onboarding",
        )
    except discord.Forbidden:
        LOGGER.warning(
            "could not grant pin_messages to role %s in guild %s (check role hierarchy)",
            role.name,
            guild.id,
        )


async def _create_student_role(guild: discord.Guild, name: str) -> discord.Role:
    bot_member = guild.me
    if bot_member is not None and bot_member.guild_permissions.pin_messages:
        try:
            return await guild.create_role(
                name=name,
                permissions=STUDENT_SLASH_COMMAND_PERMISSIONS,
                reason="Discord bot subject onboarding",
            )
        except discord.Forbidden:
            LOGGER.warning(
                "could not create role %s with pin_messages in guild %s; creating plain role",
                name,
                guild.id,
            )
    return await guild.create_role(name=name, reason="Discord bot subject onboarding")


async def _ensure_staff_role(guild: discord.Guild, name: str) -> discord.Role:
    """Ensure a staff role exists; grant slash visibility perms when the bot can."""
    existing = _find_by_name(guild.roles, name)
    if existing is not None:
        await _try_upgrade_staff_role_permissions(guild, existing)
        return existing
    return await _create_staff_role(guild, name)


async def _try_upgrade_staff_role_permissions(guild: discord.Guild, role: discord.Role) -> None:
    if role.permissions.manage_messages:
        return
    bot_member = guild.me
    if bot_member is None or not bot_member.guild_permissions.manage_messages:
        LOGGER.warning(
            "skipping manage_messages grant for role %s in guild %s: bot lacks Manage Messages",
            role.name,
            guild.id,
        )
        return
    try:
        await role.edit(
            permissions=(role.permissions | STAFF_SLASH_COMMAND_PERMISSIONS)
            & ~STUDENT_SLASH_COMMAND_PERMISSIONS,
            reason="Discord bot subject onboarding",
        )
    except discord.Forbidden:
        LOGGER.warning(
            "could not grant manage_messages to role %s in guild %s (check role hierarchy)",
            role.name,
            guild.id,
        )


async def _create_staff_role(guild: discord.Guild, name: str) -> discord.Role:
    bot_member = guild.me
    if bot_member is not None and bot_member.guild_permissions.manage_messages:
        try:
            return await guild.create_role(
                name=name,
                permissions=STAFF_SLASH_COMMAND_PERMISSIONS,
                reason="Discord bot subject onboarding",
            )
        except discord.Forbidden:
            LOGGER.warning(
                "could not create role %s with manage_messages in guild %s; creating plain role",
                name,
                guild.id,
            )
    return await guild.create_role(name=name, reason="Discord bot subject onboarding")


class _ProvisioningPreconditionBlocked(Exception):
    """Local precondition failed before or instead of a Discord API call."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _warn_if_everyone_breaks_student_slash_isolation(guild: discord.Guild) -> None:
    if guild.default_role.permissions.pin_messages:
        LOGGER.warning(
            "@everyone has Pin Messages in guild %s; staff may see student slash commands "
            "— disable Pin Messages on @everyone",
            guild.id,
        )


def _ensure_bot_guild_permissions(guild: discord.Guild) -> None:
    """Require Manage Channels + Manage Roles before mutating surfaces."""
    bot_member = guild.me
    if bot_member is None:
        raise _ProvisioningPreconditionBlocked("bot_member_unavailable")
    permissions = bot_member.guild_permissions
    if not permissions.manage_channels:
        raise _ProvisioningPreconditionBlocked("missing_manage_channels")
    if not permissions.manage_roles:
        raise _ProvisioningPreconditionBlocked("missing_manage_roles")


async def _ensure_bot_can_manage_course_roles(
    guild: discord.Guild,
    *,
    roles: Sequence[discord.Role],
) -> None:
    """Fail closed when Docente/Ayudante/Estudiante sit at or above the bot.

    Discord will not let a bot raise its own role above higher roles. Admins must
    drag the bot role up once; afterward the bot can manage those roles and
    channel overwrites.
    """
    bot_member = guild.me
    if bot_member is None:
        raise _ProvisioningPreconditionBlocked("bot_member_unavailable")
    bot_top = bot_member.top_role
    blocked_names = [role.name for role in roles if role >= bot_top]
    if blocked_names:
        raise _ProvisioningPreconditionBlocked("role_hierarchy")


async def _ensure_text_channel(
    guild: discord.Guild,
    name: str,
    *,
    overwrites: list[tuple[discord.Role | discord.Member, discord.PermissionOverwrite]]
    | None = None,
) -> discord.TextChannel:
    existing = _find_by_name(guild.text_channels, name)
    if existing is not None:
        if overwrites:
            await _apply_overwrites(existing, overwrites)
        return existing
    if overwrites is None:
        return await guild.create_text_channel(
            name=name,
            reason="Discord bot subject onboarding",
        )
    return await guild.create_text_channel(
        name=name,
        reason="Discord bot subject onboarding",
        overwrites=dict(overwrites),
    )


async def _apply_overwrites(
    channel: discord.TextChannel,
    overwrites: list[tuple[discord.Role | discord.Member, discord.PermissionOverwrite]],
) -> None:
    """Apply channel overwrites in order (allows before @everyone deny)."""
    for target, overwrite in overwrites:
        await channel.set_permissions(
            target,
            overwrite=overwrite,
            reason="Discord bot subject onboarding",
        )


def _teacher_channel_overwrites(
    guild: discord.Guild,
    *,
    teacher_role: discord.Role,
    assistant_role: discord.Role,
) -> list[tuple[discord.Role | discord.Member, discord.PermissionOverwrite]]:
    """Private teacher surfaces: allow staff/bot first, then hide from @everyone.

    Order matters when healing existing channels: denying @everyone first and then
    failing to grant Docente/Ayudante (role hierarchy) leaves the channel admin-only.
    """

    def staff_access() -> discord.PermissionOverwrite:
        return discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        )

    ordered: list[tuple[discord.Role | discord.Member, discord.PermissionOverwrite]] = []
    bot_member = guild.me
    if bot_member is not None:
        ordered.append((bot_member, staff_access()))
    ordered.append((teacher_role, staff_access()))
    ordered.append((assistant_role, staff_access()))
    ordered.append((guild.default_role, discord.PermissionOverwrite(view_channel=False)))
    return ordered


def _find_by_name[T](items: Sequence[T], name: str) -> T | None:
    normalized = name.casefold()
    for item in items:
        if str(getattr(item, "name", "")).casefold() == normalized:
            return item
    return None


def _blocked(
    *,
    guild: discord.Guild,
    guild_id: GuildId,
    reason: str,
) -> GuildProvisioningBlocked:
    return GuildProvisioningBlocked(
        guild_id=guild_id,
        reason=reason,
        setup_channel_id=_setup_channel_id(guild),
        body=_blocked_body(reason),
    )


def _blocked_body(reason: str) -> str:
    if reason == "role_hierarchy":
        return (
            "No pude configurar los canales docentes: mi rol está por debajo de "
            "Docente/Ayudante/Estudiante. Discord no permite que un bot se suba solo — "
            "en Configuración del servidor → Roles, arrastrá el rol del bot por encima "
            "de esos tres y reiniciá el bot."
        )
    if reason == "channel_inaccessible":
        return (
            "No pude editar los canales docentes (Missing Access): quedaron privados "
            "sin acceso para el bot. En bot-material-docente, bot-feedback-docente y "
            "bot-crisis-docente, agregá el rol del bot (Ver canal) — o desactivá "
            "temporalmente Canal privado — y reiniciá el bot para que termine el sync."
        )
    if reason in {"missing_manage_channels", "missing_manage_roles", "missing_permissions"}:
        return (
            "No pude configurar canales/roles: faltan permisos del bot. "
            "Re-invitá el bot con Manage Channels y Manage Roles marcados "
            "(OAuth2 → URL Generator, scopes bot + applications.commands), "
            "asegurate de que su rol esté por encima de Docente/Ayudante/Estudiante, "
            "y reiniciá el bot."
        )
    return (
        "No pude completar la configuración automática del servidor. "
        "Revisá que el bot tenga permisos para ver canales, crear canales y roles "
        "(Manage Channels + Manage Roles), con su rol por encima de "
        "Estudiante/Docente/Ayudante, o cargá la materia manualmente con el seed "
        "de subject_registry."
    )


def _setup_channel_id(guild: discord.Guild) -> DiscordChannelId | None:
    system_channel = getattr(guild, "system_channel", None)
    if system_channel is not None:
        return DiscordChannelId(str(system_channel.id))
    text_channels = getattr(guild, "text_channels", ())
    if text_channels:
        return DiscordChannelId(str(text_channels[0].id))
    return None
