"""Discord gateway for the DM-only /cambiar-materia subject switch command."""

from __future__ import annotations

import unicodedata

from discord_bot.domain.models import (
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.dm_subject_binding import DmSubjectBinding
from discord_bot.domain.ports.dm_subject_candidate_resolver import DmSubjectCandidateResolver
from discord_bot.domain.ports.subject_registry import SubjectRegistry

SubjectOption = tuple[SubjectId, SubjectDisplayName]

# Discord autocomplete (and Select) reject more than 25 choices/options.
_MAX_AUTOCOMPLETE_CHOICES = 25

SUBJECT_SWITCH_NO_ELIGIBLE_REPLY = "No estás inscripto en ninguna materia habilitada para DM."
SUBJECT_SWITCH_REJECTED_REPLY = (
    "Esa materia ya no está disponible para vos; volvé a ejecutar el comando "
    "para ver tus opciones actuales."
)


def _display_fold(text: str) -> str:
    """Fold a label for case- and accent-insensitive compare (e.g. 'Á' → 'a')."""
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).casefold()


def _display_sort_key(display_name: SubjectDisplayName) -> str:
    """Order by the visible name, ignoring case and accents."""
    return _display_fold(str(display_name))


def filter_options_by_prefix(
    options: tuple[SubjectOption, ...],
    *,
    prefix: str,
    limit: int = _MAX_AUTOCOMPLETE_CHOICES,
) -> tuple[SubjectOption, ...]:
    """Return up to `limit` eligible options whose display name starts with `prefix`."""
    folded_prefix = _display_fold(prefix)
    if not folded_prefix:
        return options[:limit]
    matched = tuple(
        option for option in options if _display_fold(str(option[1])).startswith(folded_prefix)
    )
    return matched[:limit]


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
