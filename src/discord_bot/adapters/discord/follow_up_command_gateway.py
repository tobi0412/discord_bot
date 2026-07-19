"""Discord gateway for student follow-up opt-in commands."""

from __future__ import annotations

from discord_bot.adapters.discord._subject_lookup import subject_for_guild_or_none
from discord_bot.domain.models import UserId
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.subject_registry import SubjectRegistry

FOLLOW_UP_UNREGISTERED_REPLY = (
    "Este servidor no está registrado para ninguna materia; no puedo cambiar "
    "tu preferencia de seguimiento."
)
FOLLOW_UP_ENABLED_REPLY = (
    "Listo: activaste el seguimiento. Puedo escribirte por DM con un repaso "
    "corto unos días después de tus consultas. Lo desactivás cuando quieras "
    "con /seguimiento-desactivar."
)
FOLLOW_UP_DISABLED_REPLY = (
    "Listo: desactivaste el seguimiento. No te voy a escribir de forma "
    "proactiva. Podés reactivarlo con /seguimiento-activar."
)


class FollowUpCommandGateway:
    """Persist explicit student follow-up decisions from slash commands."""

    def __init__(
        self,
        *,
        subject_registry: SubjectRegistry,
        follow_up_store: FollowUpStore,
    ) -> None:
        self._subject_registry = subject_registry
        self._follow_up_store = follow_up_store

    async def handle_seguimiento(
        self,
        *,
        guild_id: str | None,
        user_id: str,
        enabled: bool,
    ) -> str:
        if guild_id is None:
            return FOLLOW_UP_UNREGISTERED_REPLY
        subject_id = await subject_for_guild_or_none(self._subject_registry, guild_id)
        if subject_id is None:
            return FOLLOW_UP_UNREGISTERED_REPLY
        await self._follow_up_store.set_follow_up(
            user_id=UserId(user_id),
            subject_id=subject_id,
            enabled=enabled,
            dm_contactable=enabled,
        )
        return FOLLOW_UP_ENABLED_REPLY if enabled else FOLLOW_UP_DISABLED_REPLY
