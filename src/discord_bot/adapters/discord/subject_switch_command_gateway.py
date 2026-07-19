"""Discord gateway for the DM-only /cambiar-materia subject switch command."""

from __future__ import annotations

import unicodedata

import discord
from discord import app_commands

from discord_bot.domain.models import (
    SubjectDisplayName,
    SubjectId,
    UserId,
)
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


def subject_switch_prompt(*, page: int, page_count: int) -> str:
    """Prompt copy for the select; includes page markers when Discord needs paging."""
    if page_count <= 1:
        return SUBJECT_SWITCH_PROMPT
    return f"Elegí la materia para tus DMs (página {page} de {page_count}):"


def _display_sort_key(display_name: SubjectDisplayName) -> str:
    """Order by the visible name, ignoring case and accents (e.g. 'Á' sorts as 'a')."""
    normalized = unicodedata.normalize("NFKD", str(display_name))
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).casefold()


def _page_count(option_count: int) -> int:
    return max(1, (option_count + _MAX_SELECT_OPTIONS - 1) // _MAX_SELECT_OPTIONS)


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
        uid = UserId(user_id)
        eligible = await self._dm_candidate_resolver.eligible_subjects(uid)
        if target not in eligible:
            return SUBJECT_SWITCH_REJECTED_REPLY
        registration = await self._subject_registry.registration_for_subject(target)
        if registration is None:
            return SUBJECT_SWITCH_REJECTED_REPLY
        await self._dm_binding.bind(user_id=uid, subject_id=target)
        return f"Listo: a partir de ahora tus mensajes por DM van a {registration.display_name}."


class _SubjectSwitchSelect(discord.ui.Select["_SubjectSwitchView"]):
    """Dumb glue: renders one page of `eligible_options` and forwards the pick to `bind`."""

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
                for subject_id, display_name in options
            ],
        )
        self._gateway = gateway

    async def callback(self, interaction: discord.Interaction) -> None:
        reply = await self._gateway.bind(
            user_id=str(interaction.user.id),
            subject_id=self.values[0],
        )
        await interaction.response.send_message(reply, ephemeral=True)


class _PageButton(discord.ui.Button["_SubjectSwitchView"]):
    """Flip the select to the previous or next page of eligible subjects."""

    def __init__(self, *, label: str, delta: int, disabled: bool) -> None:
        super().__init__(
            label=label,
            style=discord.ButtonStyle.secondary,
            disabled=disabled,
        )
        self._delta = delta

    async def callback(self, interaction: discord.Interaction) -> None:
        # Component ACK/edit stays in the Discord adapter (same as other slash
        # gateways' interaction.response / followup). OutboundDispatcher is the
        # sole writer for policy-approved agent/substantive publishes; its
        # edit-target path does not carry discord.ui.View payloads.
        view = self.view
        if not isinstance(view, _SubjectSwitchView):
            return
        view.turn_page(self._delta)
        await interaction.response.edit_message(content=view.prompt(), view=view)


class _SubjectSwitchView(discord.ui.View):
    """Hosts a paged subject select so every eligible subject stays reachable."""

    def __init__(
        self,
        *,
        gateway: SubjectSwitchCommandGateway,
        options: tuple[SubjectOption, ...],
    ) -> None:
        super().__init__(timeout=180)
        self._gateway = gateway
        self._options = options
        self._page = 0
        self._rebuild()

    @property
    def page(self) -> int:
        return self._page + 1

    @property
    def page_count(self) -> int:
        return _page_count(len(self._options))

    def prompt(self) -> str:
        return subject_switch_prompt(page=self.page, page_count=self.page_count)

    def turn_page(self, delta: int) -> None:
        self._page = min(max(self._page + delta, 0), self.page_count - 1)
        self._rebuild()

    def _page_options(self) -> tuple[SubjectOption, ...]:
        start = self._page * _MAX_SELECT_OPTIONS
        return self._options[start : start + _MAX_SELECT_OPTIONS]

    def _rebuild(self) -> None:
        self.clear_items()
        self.add_item(_SubjectSwitchSelect(gateway=self._gateway, options=self._page_options()))
        if self.page_count > 1:
            self.add_item(_PageButton(label="Anterior", delta=-1, disabled=self._page == 0))
            self.add_item(
                _PageButton(
                    label="Siguiente",
                    delta=1,
                    disabled=self._page >= self.page_count - 1,
                )
            )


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
        await interaction.followup.send(view.prompt(), view=view, ephemeral=True)

    tree.add_command(cambiar_materia)
