"""Persistent Discord buttons for teacher crisis-thread actions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import discord

from discord_bot.adapters.discord._membership import participant_role
from discord_bot.domain.crisis import (
    CRISIS_THREAD_CLOSE_COMMAND,
    CRISIS_THREAD_EXPAND_DM_COMMAND,
    CrisisCaseClosed,
    CrisisThreadCommandIgnored,
    CrisisThreadCommandRequest,
    CrisisTranscriptExpansionPublished,
    GatewayFailed,
    GatewayUnavailable,
)
from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisThreadRef,
    GuildId,
    ParticipantRole,
    UserId,
)
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.subject import SubjectRegistration

CUSTOM_ID_PREFIX = "crisis:v1:"
_ACTION_EXPAND = "expand"
_ACTION_CLOSE = "close"
_ACTION_CLOSE_CONFIRM = "close-confirm"
_ACTION_CLOSE_CANCEL = "close-cancel"

_EPHEMERAL_EXPAND_OK = "Solicitud enviada."
_EPHEMERAL_CLOSE_OK = "Caso cerrado."
_EPHEMERAL_CLOSE_CANCELLED = "Cancelado."
_EPHEMERAL_CLOSE_PROMPT = "¿Cerrar el caso?"
_EPHEMERAL_UNAUTHORIZED = "No tenés permiso para esta acción en el hilo de crisis."
_EPHEMERAL_INACTIVE = "Este caso ya no está activo."
_EPHEMERAL_UNAVAILABLE = "No pude completar la acción ahora. Reintentá en unos minutos."
_EPHEMERAL_FAILED = "No pude completar la acción. Revisá el hilo o reintentá."

_VALID_ACTIONS = frozenset(
    {
        _ACTION_EXPAND,
        _ACTION_CLOSE,
        _ACTION_CLOSE_CONFIRM,
        _ACTION_CLOSE_CANCEL,
    }
)


@dataclass(frozen=True, slots=True)
class ParsedCrisisThreadCustomId:
    case_id: str
    action: str


def encode_crisis_thread_custom_id(*, case_id: str, action: str) -> str:
    return f"{CUSTOM_ID_PREFIX}{case_id}:{action}"


def parse_crisis_thread_custom_id(custom_id: str) -> ParsedCrisisThreadCustomId | None:
    if not custom_id.startswith(CUSTOM_ID_PREFIX):
        return None
    rest = custom_id[len(CUSTOM_ID_PREFIX) :]
    case_id, sep, action = rest.partition(":")
    if not sep or not case_id or action not in _VALID_ACTIONS:
        return None
    return ParsedCrisisThreadCustomId(case_id=case_id, action=action)


def build_crisis_thread_view(*, case_id: str) -> discord.ui.View:
    """Persistent action buttons for the initial crisis package message."""

    view = discord.ui.View(timeout=None)
    view.add_item(
        discord.ui.Button(
            style=discord.ButtonStyle.primary,
            label="Ampliar historial DM",
            custom_id=encode_crisis_thread_custom_id(case_id=case_id, action=_ACTION_EXPAND),
        )
    )
    view.add_item(
        discord.ui.Button(
            style=discord.ButtonStyle.danger,
            label="Cerrar caso",
            custom_id=encode_crisis_thread_custom_id(case_id=case_id, action=_ACTION_CLOSE),
        )
    )
    return view


def build_crisis_close_confirm_view(*, case_id: str) -> discord.ui.View:
    """Ephemeral confirm/cancel for closing a crisis case."""

    view = discord.ui.View(timeout=None)
    view.add_item(
        discord.ui.Button(
            style=discord.ButtonStyle.danger,
            label="Confirmar",
            custom_id=encode_crisis_thread_custom_id(case_id=case_id, action=_ACTION_CLOSE_CONFIRM),
        )
    )
    view.add_item(
        discord.ui.Button(
            style=discord.ButtonStyle.secondary,
            label="Cancelar",
            custom_id=encode_crisis_thread_custom_id(case_id=case_id, action=_ACTION_CLOSE_CANCEL),
        )
    )
    return view


async def handle_crisis_thread_component(
    interaction: discord.Interaction,
    *,
    subject_registry: SubjectRegistry,
    crisis_escalation: CrisisEscalation,
    now: Callable[[], datetime] | None = None,
) -> bool:
    """Handle a crisis-thread button click. Returns True if custom_id matched."""

    if interaction.data is None:
        return False
    custom_id = interaction.data.get("custom_id")
    if not isinstance(custom_id, str):
        return False
    parsed = parse_crisis_thread_custom_id(custom_id)
    if parsed is None:
        return False

    clock = now or (lambda: datetime.now(UTC))

    if parsed.action == _ACTION_CLOSE_CANCEL:
        await interaction.response.edit_message(
            content=_EPHEMERAL_CLOSE_CANCELLED,
            view=None,
        )
        return True

    registration = await _registration_for_interaction(
        interaction, subject_registry=subject_registry
    )
    if registration is None or not _is_staff(interaction, registration=registration):
        if interaction.response.is_done():
            await interaction.followup.send(_EPHEMERAL_UNAUTHORIZED, ephemeral=True)
        else:
            await interaction.response.send_message(
                _EPHEMERAL_UNAUTHORIZED,
                ephemeral=True,
            )
        return True

    if parsed.action == _ACTION_CLOSE:
        await interaction.response.send_message(
            _EPHEMERAL_CLOSE_PROMPT,
            ephemeral=True,
            view=build_crisis_close_confirm_view(case_id=parsed.case_id),
        )
        return True

    await interaction.response.defer(ephemeral=True)

    channel_id = str(interaction.channel_id) if interaction.channel_id is not None else ""
    if not channel_id:
        await interaction.followup.send(_EPHEMERAL_FAILED, ephemeral=True)
        return True

    body = (
        CRISIS_THREAD_EXPAND_DM_COMMAND
        if parsed.action == _ACTION_EXPAND
        else CRISIS_THREAD_CLOSE_COMMAND
    )
    result = await crisis_escalation.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=CrisisThreadRef(channel_id),
            requester_user_id=UserId(str(interaction.user.id)),
            body=body,
            requested_at=clock(),
            expected_case_id=CrisisCaseId(parsed.case_id),
        )
    )

    clear_confirm = parsed.action == _ACTION_CLOSE_CONFIRM

    async def _reply(content: str) -> None:
        if clear_confirm:
            await interaction.edit_original_response(content=content, view=None)
        else:
            await interaction.followup.send(content, ephemeral=True)

    if isinstance(result, CrisisTranscriptExpansionPublished):
        await _reply(_EPHEMERAL_EXPAND_OK)
        return True
    if isinstance(result, CrisisCaseClosed):
        await _reply(_EPHEMERAL_CLOSE_OK)
        return True
    if isinstance(result, CrisisThreadCommandIgnored):
        await _reply(_EPHEMERAL_INACTIVE)
        return True
    if isinstance(result, GatewayUnavailable):
        await _reply(_EPHEMERAL_UNAVAILABLE)
        return True
    if isinstance(result, GatewayFailed):
        await _reply(_EPHEMERAL_FAILED)
        return True

    await _reply(_EPHEMERAL_FAILED)
    return True


async def _registration_for_interaction(
    interaction: discord.Interaction,
    *,
    subject_registry: SubjectRegistry,
) -> SubjectRegistration | None:
    guild_id = str(interaction.guild_id) if interaction.guild_id is not None else None
    if guild_id is None:
        return None
    subject_id = await subject_registry.subject_for_guild(GuildId(guild_id))
    if subject_id is None:
        return None
    return await subject_registry.registration_for_subject(subject_id)


def _is_staff(
    interaction: discord.Interaction,
    *,
    registration: SubjectRegistration,
) -> bool:
    role_ids = tuple(
        str(role.id)
        for role in getattr(interaction.user, "roles", ())
        if getattr(role, "id", None) is not None
    )
    role = participant_role(role_ids=role_ids, registration=registration)
    return role in (ParticipantRole.TEACHER, ParticipantRole.ASSISTANT)
