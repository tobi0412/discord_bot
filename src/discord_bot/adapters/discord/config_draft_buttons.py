"""Ephemeral Discord buttons for A6 Config draft confirmation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import discord

from discord_bot.domain.config_update import ConfigStoreField

CUSTOM_ID_PREFIX = "a6cfg:v1:"
_ACTION_CANCEL = "cancel"

_BUTTON_LABEL = {
    ConfigStoreField.DATES: "Confirmar fecha",
    ConfigStoreField.RULES: "Confirmar reglas",
    ConfigStoreField.MODALITY: "Confirmar modalidad",
    ConfigStoreField.ACTIVE_EVALUABLES: "Confirmar evaluable",
}


@dataclass(frozen=True, slots=True)
class ParsedConfigDraftCustomId:
    subject_id: str
    draft_id: str
    action: str
    fields: tuple[ConfigStoreField, ...]


class ConfigDraftConfirmHandler(Protocol):
    async def confirm_config_fields(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        user_id: str,
        role_ids: tuple[str, ...],
        draft_id: str,
        fields: tuple[ConfigStoreField, ...],
    ) -> TeacherConfigEphemeralReply: ...


@dataclass(frozen=True, slots=True)
class TeacherConfigEphemeralReply:
    """Ephemeral teacher Config reply (no channel publish)."""

    body: str
    draft_id: str | None = None
    subject_id: str | None = None
    pending_fields: tuple[ConfigStoreField, ...] = ()


def encode_config_draft_custom_id(
    *,
    subject_id: str,
    draft_id: str,
    action: str,
) -> str:
    return f"{CUSTOM_ID_PREFIX}{subject_id}:{draft_id}:{action}"


def parse_config_field_csv(raw: str) -> tuple[ConfigStoreField, ...] | None:
    """Parse a comma-separated ConfigStoreField list; None if empty or invalid."""

    names = [part.strip() for part in raw.split(",") if part.strip()]
    if not names:
        return None
    fields: list[ConfigStoreField] = []
    for name in names:
        try:
            fields.append(ConfigStoreField(name))
        except ValueError:
            return None
    return tuple(fields)


def parse_config_draft_custom_id(custom_id: str) -> ParsedConfigDraftCustomId | None:
    if not custom_id.startswith(CUSTOM_ID_PREFIX):
        return None
    rest = custom_id[len(CUSTOM_ID_PREFIX) :]
    parts = rest.split(":")
    if len(parts) < 3:
        return None
    subject_id, draft_id, action = parts[0], parts[1], ":".join(parts[2:])
    if not subject_id or not draft_id or not action:
        return None
    if action == _ACTION_CANCEL:
        return ParsedConfigDraftCustomId(
            subject_id=subject_id,
            draft_id=draft_id,
            action=_ACTION_CANCEL,
            fields=(),
        )
    if action.startswith("all:"):
        fields = parse_config_field_csv(action.removeprefix("all:"))
        if fields is None:
            return None
        return ParsedConfigDraftCustomId(
            subject_id=subject_id,
            draft_id=draft_id,
            action="all",
            fields=fields,
        )
    try:
        field = ConfigStoreField(action)
    except ValueError:
        return None
    return ParsedConfigDraftCustomId(
        subject_id=subject_id,
        draft_id=draft_id,
        action=field.value,
        fields=(field,),
    )


def view_for_config_reply(reply: TeacherConfigEphemeralReply) -> discord.ui.View | None:
    """Build confirmation buttons when the reply still has pending draft fields."""

    if not (reply.pending_fields and reply.draft_id and reply.subject_id):
        return None
    return build_config_draft_view(
        subject_id=reply.subject_id,
        draft_id=reply.draft_id,
        pending_fields=reply.pending_fields,
    )


def build_config_draft_view(
    *,
    subject_id: str,
    draft_id: str,
    pending_fields: tuple[ConfigStoreField, ...],
) -> discord.ui.View:
    """Build ephemeral confirmation buttons (timeout None for persistence)."""

    view = discord.ui.View(timeout=None)
    if not pending_fields:
        return view

    field_csv = ",".join(field.value for field in pending_fields)
    count = len(pending_fields)

    if count == 1:
        field = pending_fields[0]
        view.add_item(
            _draft_button(
                style=discord.ButtonStyle.success,
                label="Confirmar",
                subject_id=subject_id,
                draft_id=draft_id,
                action=field.value,
            )
        )
    else:
        if count <= 3:
            for field in pending_fields:
                view.add_item(
                    _draft_button(
                        style=discord.ButtonStyle.primary,
                        label=_BUTTON_LABEL[field],
                        subject_id=subject_id,
                        draft_id=draft_id,
                        action=field.value,
                    )
                )
        view.add_item(
            _draft_button(
                style=discord.ButtonStyle.success,
                label="Confirmar todo",
                subject_id=subject_id,
                draft_id=draft_id,
                action=f"all:{field_csv}",
            )
        )

    view.add_item(
        _draft_button(
            style=discord.ButtonStyle.secondary,
            label="Cancelar",
            subject_id=subject_id,
            draft_id=draft_id,
            action=_ACTION_CANCEL,
        )
    )
    return view


async def handle_config_draft_component(
    interaction: discord.Interaction,
    *,
    gateway: ConfigDraftConfirmHandler,
) -> bool:
    """Handle a config-draft button click. Returns True if custom_id matched."""

    if interaction.data is None:
        return False
    custom_id = interaction.data.get("custom_id")
    if not isinstance(custom_id, str):
        return False
    parsed = parse_config_draft_custom_id(custom_id)
    if parsed is None:
        return False

    await interaction.response.defer(ephemeral=True)
    guild_id = str(interaction.guild_id) if interaction.guild_id is not None else None
    channel_id = str(interaction.channel_id) if interaction.channel_id is not None else ""
    user_id = str(interaction.user.id)
    role_ids = _role_ids(interaction)

    if parsed.action == _ACTION_CANCEL:
        await interaction.edit_original_response(
            content="Borrador cancelado. No se publicó ningún cambio.",
            view=None,
        )
        return True

    reply = await gateway.confirm_config_fields(
        guild_id=guild_id,
        channel_id=channel_id,
        user_id=user_id,
        role_ids=role_ids,
        draft_id=parsed.draft_id,
        fields=parsed.fields,
    )
    await interaction.edit_original_response(
        content=reply.body,
        view=view_for_config_reply(reply),
    )
    return True


def _draft_button(
    *,
    style: discord.ButtonStyle,
    label: str,
    subject_id: str,
    draft_id: str,
    action: str,
) -> discord.ui.Button[discord.ui.View]:
    return discord.ui.Button(
        style=style,
        label=label,
        custom_id=encode_config_draft_custom_id(
            subject_id=subject_id,
            draft_id=draft_id,
            action=action,
        ),
    )


def _role_ids(interaction: discord.Interaction) -> tuple[str, ...]:
    roles = getattr(interaction.user, "roles", ())
    return tuple(str(role.id) for role in roles if getattr(role, "id", None) is not None)
