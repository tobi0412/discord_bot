"""DM subject-disambiguation select menu (custom_id + component handler)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import discord

from discord_bot.domain.models import SubjectId, UserId
from discord_bot.domain.ports.outbound_dispatcher import OutboundSelectMenu, OutboundSelectOption
from discord_bot.domain.subject import SubjectRegistration

CUSTOM_ID_PREFIX = "dmsub:v1"
DM_SUBJECT_SELECT_CUSTOM_ID = CUSTOM_ID_PREFIX
_PLACEHOLDER = "Elegí la materia"
_SELECT_LABEL_MAX = 100


@dataclass(frozen=True, slots=True)
class SubjectPickClaim:
    """Validated pending DM choice ready to replay after the picker ack."""

    user_id: UserId
    subject_id: SubjectId
    original_message: str
    display_name: str

    @property
    def ack(self) -> str:
        return f"Listo: seguimos con **{self.display_name}**."


@dataclass(frozen=True, slots=True)
class ParsedDmSubjectSelect:
    """A select interaction that targets the DM subject picker."""

    subject_id: str


class DmSubjectPickerCompleter(Protocol):
    """Claims and replays a pending DM subject choice from a select interaction."""

    async def claim_subject_pick(
        self,
        *,
        user_id: str,
        subject_id: str,
    ) -> SubjectPickClaim | None:
        """Validate and clear pending; return claim for ack + replay."""

    async def replay_subject_pick(
        self,
        claim: SubjectPickClaim,
        *,
        channel_id: str,
    ) -> None:
        """Bind subject and replay the buffered original message."""


def build_dm_subject_select_menu(
    candidates: tuple[SubjectRegistration, ...],
) -> OutboundSelectMenu:
    """Build the outbound select menu for eligible DM subjects."""

    return OutboundSelectMenu(
        custom_id=DM_SUBJECT_SELECT_CUSTOM_ID,
        placeholder=_PLACEHOLDER,
        options=tuple(
            OutboundSelectOption(
                label=str(registration.display_name)[:_SELECT_LABEL_MAX],
                value=str(registration.subject_id),
            )
            for registration in candidates
        ),
    )


def parse_dm_subject_select(interaction: discord.Interaction) -> ParsedDmSubjectSelect | None:
    """Parse a DM subject-picker select; None if this interaction is not ours."""

    if interaction.data is None:
        return None
    custom_id = interaction.data.get("custom_id")
    if custom_id != DM_SUBJECT_SELECT_CUSTOM_ID:
        return None
    values = interaction.data.get("values")
    if not isinstance(values, list) or not values:
        return None
    subject_id = values[0]
    if not isinstance(subject_id, str) or subject_id.strip() == "":
        return None
    return ParsedDmSubjectSelect(subject_id=subject_id.strip())


async def handle_dm_subject_component(
    interaction: discord.Interaction,
    *,
    completer: DmSubjectPickerCompleter,
) -> bool:
    """Handle a DM subject select. Returns True if custom_id matched."""

    parsed = parse_dm_subject_select(interaction)
    if parsed is None:
        return False

    user_id = str(interaction.user.id)
    channel_id = str(interaction.channel_id) if interaction.channel_id is not None else ""
    claim = await completer.claim_subject_pick(
        user_id=user_id,
        subject_id=parsed.subject_id,
    )
    if claim is None:
        if not interaction.response.is_done():
            await interaction.response.send_message(
                "No hay una elección de materia pendiente, o ya expiró. Escribime de nuevo por DM.",
                ephemeral=True,
            )
        return True

    if not interaction.response.is_done():
        await interaction.response.edit_message(content=claim.ack, view=None)
    await completer.replay_subject_pick(claim, channel_id=channel_id)
    return True
