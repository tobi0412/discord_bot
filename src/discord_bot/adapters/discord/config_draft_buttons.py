"""Ephemeral Discord buttons for A6 Config draft confirmation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import discord

from discord_bot.domain.config_operations import assistance_mode_ui_label
from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigStoreFieldValue,
    ConfigUpdateFieldProposal,
)

CUSTOM_ID_PREFIX = "a6cfg:v1:"
_ACTION_CANCEL = "cancel"
_EMBED_FIELD_VALUE_MAX = 1024

_BUTTON_LABEL = {
    ConfigStoreField.DATES: "Confirmar fecha",
    ConfigStoreField.RULES: "Confirmar reglas",
    ConfigStoreField.MODALITY: "Confirmar modalidad",
    ConfigStoreField.ACTIVE_EVALUABLES: "Confirmar evaluable",
}

_FIELD_EMBED_LABEL = {
    ConfigStoreField.DATES: "Fecha nueva",
    ConfigStoreField.RULES: "Reglas",
    ConfigStoreField.MODALITY: "Modalidad",
    ConfigStoreField.ACTIVE_EVALUABLES: "Evaluable activo",
}

_FIELD_UI_SHORT = {
    ConfigStoreField.DATES: "fecha",
    ConfigStoreField.RULES: "reglas",
    ConfigStoreField.MODALITY: "modalidad",
    ConfigStoreField.ACTIVE_EVALUABLES: "evaluable activo",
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
class ConfigPreviewField:
    """One touched Config Store field for the ephemeral preview embed."""

    name: str
    value: str


@dataclass(frozen=True, slots=True)
class TeacherConfigEphemeralReply:
    """Ephemeral teacher Config reply (no channel publish)."""

    body: str
    draft_id: str | None = None
    subject_id: str | None = None
    pending_fields: tuple[ConfigStoreField, ...] = ()
    preview_fields: tuple[ConfigPreviewField, ...] = ()
    stale_fields: tuple[ConfigStoreField, ...] = ()


def preview_fields_from_proposals(
    proposals: tuple[ConfigUpdateFieldProposal, ...],
) -> tuple[ConfigPreviewField, ...]:
    """Map A6 proposals into embed field rows (current → proposed)."""

    return tuple(
        ConfigPreviewField(
            name=_FIELD_EMBED_LABEL[proposal.field],
            value=_clip_embed_value(_proposal_field_value(proposal)),
        )
        for proposal in proposals
    )


def embed_for_config_reply(reply: TeacherConfigEphemeralReply) -> discord.Embed | None:
    """Build the preview embed when structured fields or stale warnings exist."""

    if not reply.preview_fields and not reply.stale_fields:
        return None
    embed = discord.Embed(description=reply.body)
    for field in reply.preview_fields:
        embed.add_field(name=field.name, value=field.value, inline=False)
    if reply.stale_fields:
        names = ", ".join(_FIELD_UI_SHORT[field] for field in reply.stale_fields)
        embed.add_field(
            name="Revisión requerida",
            value=(
                f"La configuración oficial cambió después del borrador ({names}). "
                "Generá un preview nuevo con /actualizar-catedra."
            ),
            inline=False,
        )
    return embed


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
    parts = rest.split(":", 2)
    if len(parts) != 3:
        return None
    subject_id, draft_id, action = parts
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
        fields = parse_config_field_csv(action[len("all:") :])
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
            embed=None,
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
    config_embed = embed_for_config_reply(reply)
    config_view = view_for_config_reply(reply)
    if config_embed is not None:
        await interaction.edit_original_response(
            content="",
            embed=config_embed,
            view=config_view,
        )
    else:
        await interaction.edit_original_response(
            content=reply.body,
            embed=None,
            view=config_view,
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


def _proposal_field_value(proposal: ConfigUpdateFieldProposal) -> str:
    lines = [
        f"Actual: {_format_value(proposal.current_value)}",
        f"Propuesto: {_format_value(proposal.proposed_value)}",
    ]
    if proposal.conflicts_with_current:
        lines.append("Nota: ya difiere de lo publicado.")
    return "\n".join(lines)


def _format_value(value: ConfigStoreFieldValue | None) -> str:
    if value is None:
        return "ninguno"
    if isinstance(value, tuple):
        return _format_evaluables(value)
    return value


def _format_evaluables(items: tuple[ActiveEvaluable, ...]) -> str:
    if not items:
        return "ninguno"
    return ", ".join(
        f"{item.label} ({assistance_mode_ui_label(item.assistance_mode_floor)})" for item in items
    )


def _clip_embed_value(value: str) -> str:
    if len(value) <= _EMBED_FIELD_VALUE_MAX:
        return value
    return value[: _EMBED_FIELD_VALUE_MAX - 1] + "…"
