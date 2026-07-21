"""Ephemeral confirm buttons for destructive student memory commands."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import discord

CUSTOM_ID_PREFIX = "mem:v1:"
ACTION_BORRAR = "borrar"
ACTION_PERFIL = "perfil"
_STEP_CONFIRM = "confirm"
_STEP_CANCEL = "cancel"

_VALID_ACTIONS = frozenset({ACTION_BORRAR, ACTION_PERFIL})
_VALID_STEPS = frozenset({_STEP_CONFIRM, _STEP_CANCEL})

BORRAR_CONFIRM_PROMPT = (
    "¿Seguro que querés borrar tu historial de esta materia? Esta acción no se puede deshacer."
)
PERFIL_CONFIRM_PROMPT = (
    "¿Seguro que querés restablecer tu perfil y preferencias de seguimiento para esta materia?"
)
CANCELLED_REPLY = "Cancelado."
UNAUTHORIZED_REPLY = "Solo vos podés confirmar esta acción."

ConfirmAction = Callable[[str | None, str], Awaitable[str]]


@dataclass(frozen=True, slots=True)
class ParsedMemoryConfirmCustomId:
    action: str
    step: str
    guild_id: str
    user_id: str


def encode_memory_confirm_custom_id(
    *,
    action: str,
    step: str,
    guild_id: str,
    user_id: str,
) -> str:
    return f"{CUSTOM_ID_PREFIX}{action}:{step}:{guild_id}:{user_id}"


def parse_memory_confirm_custom_id(custom_id: str) -> ParsedMemoryConfirmCustomId | None:
    if not custom_id.startswith(CUSTOM_ID_PREFIX):
        return None
    rest = custom_id[len(CUSTOM_ID_PREFIX) :]
    action, sep, remainder = rest.partition(":")
    if not sep or action not in _VALID_ACTIONS:
        return None
    step, sep, remainder = remainder.partition(":")
    if not sep or step not in _VALID_STEPS:
        return None
    guild_id, sep, user_id = remainder.partition(":")
    if not sep or not guild_id or not user_id:
        return None
    return ParsedMemoryConfirmCustomId(
        action=action,
        step=step,
        guild_id=guild_id,
        user_id=user_id,
    )


def build_memory_confirm_view(
    *,
    action: str,
    guild_id: str,
    user_id: str,
) -> discord.ui.View:
    """Ephemeral confirm/cancel for a destructive student memory command."""

    confirm_label = "Borrar" if action == ACTION_BORRAR else "Restablecer"
    view = discord.ui.View(timeout=None)
    view.add_item(
        discord.ui.Button(
            style=discord.ButtonStyle.danger,
            label=confirm_label,
            custom_id=encode_memory_confirm_custom_id(
                action=action,
                step=_STEP_CONFIRM,
                guild_id=guild_id,
                user_id=user_id,
            ),
        )
    )
    view.add_item(
        discord.ui.Button(
            style=discord.ButtonStyle.secondary,
            label="Cancelar",
            custom_id=encode_memory_confirm_custom_id(
                action=action,
                step=_STEP_CANCEL,
                guild_id=guild_id,
                user_id=user_id,
            ),
        )
    )
    return view


async def handle_memory_confirm_component(
    interaction: discord.Interaction,
    *,
    on_borrar: ConfirmAction,
    on_perfil: ConfirmAction,
) -> bool:
    """Handle a memory confirm/cancel click. Returns True if custom_id matched."""

    if interaction.data is None:
        return False
    custom_id = interaction.data.get("custom_id")
    if not isinstance(custom_id, str):
        return False
    parsed = parse_memory_confirm_custom_id(custom_id)
    if parsed is None:
        return False

    if str(interaction.user.id) != parsed.user_id:
        if interaction.response.is_done():
            await interaction.followup.send(UNAUTHORIZED_REPLY, ephemeral=True)
        else:
            await interaction.response.send_message(UNAUTHORIZED_REPLY, ephemeral=True)
        return True

    if parsed.step == _STEP_CANCEL:
        await interaction.response.edit_message(content=CANCELLED_REPLY, view=None)
        return True

    await interaction.response.defer(ephemeral=True)
    if parsed.action == ACTION_BORRAR:
        content = await on_borrar(parsed.guild_id, parsed.user_id)
    else:
        content = await on_perfil(parsed.guild_id, parsed.user_id)
    await interaction.edit_original_response(content=content, view=None)
    return True
