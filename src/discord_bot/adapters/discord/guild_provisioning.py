"""Discord guild provisioning adapter for dynamic subject onboarding."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, cast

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


@dataclass(frozen=True, slots=True)
class ChannelGuidance:
    """Topic plus pinned instruction shown in a provisioned course channel."""

    topic: str
    instruction: str


WELCOME_CHANNEL_NAME = "bienvenida"
VERIFICATION_CHANNEL_NAME = "verificaciones"
VERIFICATION_CHANNEL_ALIASES = ("verificacion",)
STUDENT_PUBLIC_CHANNEL_NAME = "bot-estudiantes"
TEACHER_MATERIAL_CHANNEL_NAME = "bot-material-docente"
TEACHER_DIGEST_CHANNEL_NAME = "bot-feedback-docente"
TEACHER_CRISIS_CHANNEL_NAME = "bot-crisis-docente"
GENERAL_CHANNEL_NAME = "general"

WELCOME_CHANNEL_GUIDANCE = ChannelGuidance(
    topic="Canal de bienvenida: leé las reglas del curso antes de verificar tu acceso.",
    instruction=(
        "**Bienvenida.** Acá la cátedra publica reglas del curso y cómo usar el servidor. "
        "Leé estos mensajes antes de ir a `#verificaciones`."
    ),
)
VERIFICATION_CHANNEL_GUIDANCE = ChannelGuidance(
    topic="Enviá tu mail institucional acá para verificar tu acceso al curso.",
    instruction=(
        "Enviá tu **mail institucional** acá para verificar tu acceso al curso. "
        "Un docente o ayudante te asignará el rol **Estudiante**."
    ),
)
STUDENT_PUBLIC_CHANNEL_GUIDANCE = ChannelGuidance(
    topic="Mencioná al bot con @ para consultas de la materia.",
    instruction=(
        "**Consultas de la materia.** Mencioná al bot acá para preguntas de "
        "contenido o administrativas. Las respuestas son públicas para el curso."
    ),
)
TEACHER_MATERIAL_CHANNEL_GUIDANCE = ChannelGuidance(
    topic="Docentes: /incorporar-material, /actualizar-catedra o menciona al bot para incorporar.",
    instruction=(
        "**Material docente.** Subí PDFs o documentos y usá `/incorporar-material`, "
        "`/actualizar-catedra` o `@bot incorporar` para indexar contenido en la base del curso."
    ),
)
TEACHER_DIGEST_CHANNEL_GUIDANCE = ChannelGuidance(
    topic="Resúmenes semanales de feedback voluntario de estudiantes.",
    instruction=(
        "**Feedback docente.** El bot publica acá resúmenes agregados del feedback voluntario."
    ),
)
TEACHER_CRISIS_CHANNEL_GUIDANCE = ChannelGuidance(
    topic="Escalaciones de crisis: un hilo por caso activo.",
    instruction=(
        "**Crisis docente.** El bot crea o actualiza un hilo por caso activo. "
        "En el hilo usá los botones **Ampliar historial DM** y **Cerrar caso** "
        "(también funcionan `@bot ampliar-historial-dm` y `@bot cerrar-caso`)."
    ),
)

# Backward-compatible aliases for tests and callers.
VERIFICATION_CHANNEL_TOPIC = VERIFICATION_CHANNEL_GUIDANCE.topic
VERIFICATION_CHANNEL_INSTRUCTION = VERIFICATION_CHANNEL_GUIDANCE.instruction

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
            welcome_overwrites = _welcome_channel_overwrites(
                guild,
                teacher_role=teacher_role,
                assistant_role=assistant_role,
            )
            verification_overwrites = _verification_channel_overwrites(
                guild,
                teacher_role=teacher_role,
                assistant_role=assistant_role,
            )
            student_public_overwrites = _student_public_channel_overwrites(
                guild,
                student_role=student_role,
                teacher_role=teacher_role,
                assistant_role=assistant_role,
            )
            await _ensure_guided_channel(
                guild,
                WELCOME_CHANNEL_NAME,
                overwrites=welcome_overwrites,
                guidance=WELCOME_CHANNEL_GUIDANCE,
            )
            await _ensure_guided_channel(
                guild,
                VERIFICATION_CHANNEL_NAME,
                overwrites=verification_overwrites,
                guidance=VERIFICATION_CHANNEL_GUIDANCE,
                aliases=VERIFICATION_CHANNEL_ALIASES,
            )
            student_public = await _ensure_guided_channel(
                guild,
                STUDENT_PUBLIC_CHANNEL_NAME,
                overwrites=student_public_overwrites,
                guidance=STUDENT_PUBLIC_CHANNEL_GUIDANCE,
            )
            teacher_material = await _ensure_guided_channel(
                guild,
                TEACHER_MATERIAL_CHANNEL_NAME,
                overwrites=teacher_overwrites,
                guidance=TEACHER_MATERIAL_CHANNEL_GUIDANCE,
            )
            teacher_digest = await _ensure_guided_channel(
                guild,
                TEACHER_DIGEST_CHANNEL_NAME,
                overwrites=teacher_overwrites,
                guidance=TEACHER_DIGEST_CHANNEL_GUIDANCE,
            )
            teacher_crisis = await _ensure_guided_channel(
                guild,
                TEACHER_CRISIS_CHANNEL_NAME,
                overwrites=teacher_overwrites,
                guidance=TEACHER_CRISIS_CHANNEL_GUIDANCE,
            )
            await _delete_general_channel(guild)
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
    topic: str | None = None,
    aliases: tuple[str, ...] = (),
) -> discord.TextChannel:
    existing = await _resolve_text_channel(guild, name, aliases=aliases)
    if existing is not None:
        if overwrites:
            await _apply_overwrites(existing, overwrites)
        if topic is not None and (existing.topic or "") != topic:
            await _try_set_channel_topic(existing, topic, guild_id=guild.id)
        return existing
    if overwrites is None:
        if topic is None:
            return await guild.create_text_channel(
                name=name,
                reason="Discord bot subject onboarding",
            )
        return await guild.create_text_channel(
            name=name,
            reason="Discord bot subject onboarding",
            topic=topic,
        )
    if topic is None:
        return await guild.create_text_channel(
            name=name,
            reason="Discord bot subject onboarding",
            overwrites=dict(overwrites),
        )
    return await guild.create_text_channel(
        name=name,
        reason="Discord bot subject onboarding",
        overwrites=dict(overwrites),
        topic=topic,
    )


async def _resolve_text_channel(
    guild: discord.Guild,
    name: str,
    *,
    aliases: tuple[str, ...] = (),
) -> discord.TextChannel | None:
    """Find a text channel by name in cache, then via API before creating a duplicate."""
    names = (name, *aliases)
    cached = _find_text_channels_by_names(guild.text_channels, names)
    if cached:
        return _pick_text_channel(guild, name, cached)

    try:
        fetched = await guild.fetch_channels()
    except discord.Forbidden:
        LOGGER.warning("could not fetch channels for guild %s", guild.id)
        return None
    except discord.HTTPException as exc:
        LOGGER.warning("could not fetch channels for guild %s: %s", guild.id, exc)
        return None

    remote = _find_text_channels_by_names(fetched, names)
    if not remote:
        return None
    return _pick_text_channel(guild, name, remote)


def _find_text_channels_by_names(
    channels: Sequence[object],
    names: Sequence[str],
) -> list[discord.TextChannel]:
    normalized = {candidate.casefold() for candidate in names}
    matches: list[discord.TextChannel] = []
    for channel in channels:
        channel_name = str(getattr(channel, "name", ""))
        if channel_name.casefold() in normalized:
            matches.append(cast(discord.TextChannel, channel))
    return matches


def _pick_text_channel(
    guild: discord.Guild,
    canonical_name: str,
    matches: Sequence[discord.TextChannel],
) -> discord.TextChannel:
    if len(matches) == 1:
        return matches[0]
    preferred = _find_by_name(matches, canonical_name)
    chosen = preferred or matches[0]
    LOGGER.warning(
        "multiple #%s channels in guild %s (ids=%s); using #%s (%s)",
        canonical_name,
        guild.id,
        [channel.id for channel in matches],
        chosen.name,
        chosen.id,
    )
    return chosen


async def _try_set_channel_topic(
    channel: discord.TextChannel,
    topic: str,
    *,
    guild_id: int,
) -> None:
    try:
        await channel.edit(topic=topic, reason="Discord bot subject onboarding")
        LOGGER.info(
            "set topic on #%s (%s) in guild %s",
            channel.name,
            channel.id,
            guild_id,
        )
    except discord.Forbidden:
        LOGGER.warning(
            "could not set topic on #%s (%s) in guild %s (missing Manage Channels?)",
            channel.name,
            channel.id,
            guild_id,
        )
    except discord.HTTPException as exc:
        LOGGER.warning(
            "could not set topic on #%s (%s) in guild %s: %s",
            channel.name,
            channel.id,
            guild_id,
            exc,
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


async def _ensure_guided_channel(
    guild: discord.Guild,
    name: str,
    *,
    overwrites: list[tuple[discord.Role | discord.Member, discord.PermissionOverwrite]]
    | None = None,
    guidance: ChannelGuidance,
    aliases: tuple[str, ...] = (),
) -> discord.TextChannel:
    channel = await _ensure_text_channel(
        guild,
        name,
        overwrites=overwrites,
        topic=guidance.topic,
        aliases=aliases,
    )
    await _ensure_channel_guidance(channel, guild, guidance)
    return channel


async def _ensure_channel_guidance(
    channel: discord.TextChannel,
    guild: discord.Guild,
    guidance: ChannelGuidance,
) -> None:
    """Ensure topic guidance is pinned; re-pin existing bot message before posting anew."""
    bot_member = guild.me
    if bot_member is None:
        return
    try:
        pins = await channel.pins()
    except discord.Forbidden:
        LOGGER.warning(
            "could not read pins in #%s for guild %s",
            channel.name,
            guild.id,
        )
        return
    except discord.HTTPException as exc:
        LOGGER.warning(
            "could not read pins in #%s for guild %s: %s",
            channel.name,
            guild.id,
            exc,
        )
        return

    for pin in pins:
        if _is_channel_guidance_message(
            pin,
            bot_member_id=bot_member.id,
            instruction=guidance.instruction,
        ):
            return

    existing = await _find_channel_guidance_message(
        channel,
        bot_member_id=bot_member.id,
        instruction=guidance.instruction,
    )
    if existing is not None:
        await _try_pin_message(
            existing,
            channel=channel,
            guild_id=guild.id,
        )
        return

    try:
        message = await channel.send(guidance.instruction)
    except discord.Forbidden:
        LOGGER.warning(
            "could not post channel guidance in #%s for guild %s",
            channel.name,
            guild.id,
        )
        return
    except discord.HTTPException as exc:
        LOGGER.warning(
            "could not post channel guidance in #%s for guild %s: %s",
            channel.name,
            guild.id,
            exc,
        )
        return

    await _try_pin_message(message, channel=channel, guild_id=guild.id)


def _is_channel_guidance_message(
    message: discord.Message,
    *,
    bot_member_id: int,
    instruction: str,
) -> bool:
    return message.author.id == bot_member_id and message.content == instruction


async def _find_channel_guidance_message(
    channel: discord.TextChannel,
    *,
    bot_member_id: int,
    instruction: str,
    limit: int = 100,
) -> discord.Message | None:
    try:
        async for message in channel.history(limit=limit):
            if _is_channel_guidance_message(
                message,
                bot_member_id=bot_member_id,
                instruction=instruction,
            ):
                return message
    except discord.Forbidden:
        LOGGER.warning(
            "could not read history in #%s for guild %s",
            channel.name,
            getattr(channel.guild, "id", "unknown"),
        )
    except discord.HTTPException as exc:
        LOGGER.warning(
            "could not read history in #%s for guild %s: %s",
            channel.name,
            getattr(channel.guild, "id", "unknown"),
            exc,
        )
    return None


async def _try_pin_message(
    message: discord.Message,
    *,
    channel: discord.TextChannel,
    guild_id: int,
) -> None:
    try:
        await message.pin(reason="Discord bot subject onboarding")
        LOGGER.info(
            "pinned channel guidance in #%s (%s) for guild %s",
            channel.name,
            channel.id,
            guild_id,
        )
    except discord.Forbidden:
        LOGGER.warning(
            "could not pin channel guidance in #%s for guild %s",
            channel.name,
            guild_id,
        )
    except discord.HTTPException as exc:
        LOGGER.warning(
            "could not pin channel guidance in #%s for guild %s: %s",
            channel.name,
            guild_id,
            exc,
        )


def _full_access() -> discord.PermissionOverwrite:
    return discord.PermissionOverwrite(
        view_channel=True,
        send_messages=True,
        read_message_history=True,
    )


def _staff_and_bot_allows(
    guild: discord.Guild,
    *,
    teacher_role: discord.Role,
    assistant_role: discord.Role,
) -> list[tuple[discord.Role | discord.Member, discord.PermissionOverwrite]]:
    ordered: list[tuple[discord.Role | discord.Member, discord.PermissionOverwrite]] = []
    bot_member = guild.me
    if bot_member is not None:
        ordered.append((bot_member, _full_access()))
    ordered.append((teacher_role, _full_access()))
    ordered.append((assistant_role, _full_access()))
    return ordered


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
    ordered = _staff_and_bot_allows(
        guild,
        teacher_role=teacher_role,
        assistant_role=assistant_role,
    )
    ordered.append((guild.default_role, discord.PermissionOverwrite(view_channel=False)))
    return ordered


def _welcome_channel_overwrites(
    guild: discord.Guild,
    *,
    teacher_role: discord.Role,
    assistant_role: discord.Role,
) -> list[tuple[discord.Role | discord.Member, discord.PermissionOverwrite]]:
    """Welcome: @everyone can view; only staff/bot can send."""
    ordered = _staff_and_bot_allows(
        guild,
        teacher_role=teacher_role,
        assistant_role=assistant_role,
    )
    ordered.append(
        (
            guild.default_role,
            discord.PermissionOverwrite(
                view_channel=True,
                send_messages=False,
                read_message_history=True,
            ),
        )
    )
    return ordered


def _verification_channel_overwrites(
    guild: discord.Guild,
    *,
    teacher_role: discord.Role,
    assistant_role: discord.Role,
) -> list[tuple[discord.Role | discord.Member, discord.PermissionOverwrite]]:
    """Verification: @everyone can view and send; staff assign Estudiante manually."""
    ordered = _staff_and_bot_allows(
        guild,
        teacher_role=teacher_role,
        assistant_role=assistant_role,
    )
    ordered.append(
        (
            guild.default_role,
            discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
            ),
        )
    )
    return ordered


def _student_public_channel_overwrites(
    guild: discord.Guild,
    *,
    student_role: discord.Role,
    teacher_role: discord.Role,
    assistant_role: discord.Role,
) -> list[tuple[discord.Role | discord.Member, discord.PermissionOverwrite]]:
    """Student tutoring: Estudiante + staff/bot; hide from unverified @everyone."""
    ordered = _staff_and_bot_allows(
        guild,
        teacher_role=teacher_role,
        assistant_role=assistant_role,
    )
    ordered.append((student_role, _full_access()))
    ordered.append((guild.default_role, discord.PermissionOverwrite(view_channel=False)))
    return ordered


async def _delete_general_channel(guild: discord.Guild) -> None:
    """Remove Discord's default general channel when present; never fail provisioning."""
    channel = _find_by_name(guild.text_channels, GENERAL_CHANNEL_NAME)
    if channel is None:
        return
    try:
        await channel.delete(reason="Discord bot subject onboarding")
    except discord.Forbidden:
        LOGGER.warning(
            "could not delete #general in guild %s (missing Manage Channels or hierarchy)",
            guild.id,
        )
    except discord.HTTPException as exc:
        LOGGER.warning("could not delete #general in guild %s: %s", guild.id, exc)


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
            "No pude editar canales privados (Missing Access): quedaron sin acceso "
            "para el bot. En bot-estudiantes, bot-material-docente, bot-feedback-docente "
            "y bot-crisis-docente, agregá el rol del bot (Ver canal) — o desactivá "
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
    welcome = _find_by_name(getattr(guild, "text_channels", ()), WELCOME_CHANNEL_NAME)
    if welcome is not None:
        return DiscordChannelId(str(welcome.id))
    system_channel = getattr(guild, "system_channel", None)
    if system_channel is not None:
        return DiscordChannelId(str(system_channel.id))
    text_channels = getattr(guild, "text_channels", ())
    if text_channels:
        return DiscordChannelId(str(text_channels[0].id))
    return None
