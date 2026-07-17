"""Discord gateway for the DM-only /cambiar-materia subject switch command."""

from __future__ import annotations

import unicodedata

import discord
from discord import app_commands

from discord_bot.domain.models import SubjectDisplayName, SubjectId, UserId
from discord_bot.domain.ports.dm_subject_binding import DmSubjectBinding
from discord_bot.domain.ports.dm_subject_candidate_resolver import DmSubjectCandidateResolver
from discord_bot.domain.ports.subject_registry import SubjectRegistry

SubjectOption = tuple[SubjectId, SubjectDisplayName]

# Discord's Select component rejects more than 25 options.
_MAX_SELECT_OPTIONS = 25

SUBJECT_SWITCH_NO_ELIGIBLE_REPLY = "No estás inscripto en ninguna materia habilitada para DM."
SUBJECT_SWITCH_REJECTED_REPLY = (
    "Esa materia ya no está disponible para vos; volvé a ejecutar el comando "
    "para ver tus opciones actuales."
)
SUBJECT_SWITCH_PROMPT = "Elegí la materia para tus DMs:"
SUBJECT_SWITCH_TRUNCATED_PROMPT = (
    f"Tenés muchas materias habilitadas; te muestro las primeras {_MAX_SELECT_OPTIONS} "
    "en orden alfabético. Elegí una para tus DMs:"
)


def _display_sort_key(display_name: SubjectDisplayName) -> str:
    """Order by the visible name, ignoring case and accents (e.g. 'Á' sorts as 'a')."""
    normalized = unicodedata.normalize("NFKD", str(display_name))
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).casefold()


class SubjectSwitchCommandGateway:
    """Handle the DM-only /cambiar-materia subject switch command.

    Persists only the DM subject binding; it never runs a student turn and
    never touches `switched_subject_id` (that precedence slot has no live
    producer — see CONTEXT.md's `subject_switch` entry).
    """

    def __init__(
        self,
        *,
        subject_registry: SubjectRegistry,
        dm_candidate_resolver: DmSubjectCandidateResolver,
        dm_binding: DmSubjectBinding,
    ) -> None:
        self._subject_registry = subject_registry
        self._dm_candidate_resolver = dm_candidate_resolver
        self._dm_binding = dm_binding

    async def eligible_options(self, user_id: str) -> tuple[SubjectOption, ...]:
        """Return the user's DM-eligible subjects as (id, display name) pairs."""
        eligible_subjects = await self._dm_candidate_resolver.eligible_subjects(UserId(user_id))
        options: list[SubjectOption] = []
        for subject_id in eligible_subjects:
            registration = await self._subject_registry.registration_for_subject(subject_id)
            if registration is None:
                continue
            options.append((subject_id, registration.display_name))
        return tuple(sorted(options, key=lambda option: _display_sort_key(option[1])))

    async def bind(self, *, user_id: str, subject_id: str) -> str:
        """Bind the user's DMs to `subject_id`, re-validated against eligibility."""
        target = SubjectId(subject_id)
        eligible = await self.eligible_options(user_id)
        display_name = next((name for sid, name in eligible if sid == target), None)
        if display_name is None:
            return SUBJECT_SWITCH_REJECTED_REPLY
        await self._dm_binding.bind(user_id=UserId(user_id), subject_id=target)
        return f"Listo: a partir de ahora tus mensajes por DM van a {display_name}."


class _SubjectSwitchSelect(discord.ui.Select["_SubjectSwitchView"]):
    """Dumb glue: renders `eligible_options` and forwards the pick to `bind`."""

    def __init__(
        self,
        *,
        gateway: SubjectSwitchCommandGateway,
        options: tuple[SubjectOption, ...],
    ) -> None:
        super().__init__(
            placeholder="Elegí una materia",
            options=[
                discord.SelectOption(label=str(display_name), value=str(subject_id))
                for subject_id, display_name in options[:_MAX_SELECT_OPTIONS]
            ],
        )
        self._gateway = gateway

    async def callback(self, interaction: discord.Interaction) -> None:
        reply = await self._gateway.bind(
            user_id=str(interaction.user.id),
            subject_id=self.values[0],
        )
        await interaction.response.send_message(reply, ephemeral=True)


class _SubjectSwitchView(discord.ui.View):
    """Dumb glue: hosts the single subject-select component."""

    def __init__(
        self,
        *,
        gateway: SubjectSwitchCommandGateway,
        options: tuple[SubjectOption, ...],
    ) -> None:
        super().__init__(timeout=180)
        self.add_item(_SubjectSwitchSelect(gateway=gateway, options=options))


def register_subject_switch_command(
    tree: app_commands.CommandTree,
    gateway: SubjectSwitchCommandGateway,
) -> None:
    """Register the DM-only /cambiar-materia subject switch command.

    Must be added to the tree *after* any per-guild `copy_global_to` loop in
    `setup_hook` — that method has no exclusion mechanism, so registering
    this global, DM-only command afterward is what keeps it out of guild
    command lists (see ADR-0005).
    """

    @app_commands.command(
        name="cambiar-materia",
        description="Cambiar la materia a la que se dirigen tus mensajes por DM",
    )
    @app_commands.allowed_contexts(guilds=False, dms=True, private_channels=True)
    async def cambiar_materia(interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        options = await gateway.eligible_options(str(interaction.user.id))
        if not options:
            await interaction.followup.send(SUBJECT_SWITCH_NO_ELIGIBLE_REPLY, ephemeral=True)
            return
        view = _SubjectSwitchView(gateway=gateway, options=options)
        prompt = (
            SUBJECT_SWITCH_TRUNCATED_PROMPT
            if len(options) > _MAX_SELECT_OPTIONS
            else SUBJECT_SWITCH_PROMPT
        )
        await interaction.followup.send(prompt, view=view, ephemeral=True)

    tree.add_command(cambiar_materia)
