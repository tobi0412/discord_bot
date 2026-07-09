"""Discord gateway for student memory commands (own-partition only)."""

from __future__ import annotations

from discord_bot.domain.models import GuildId, StmSnapshot, SubjectId, UserId
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.memory_store import MemoryStore
from discord_bot.domain.ports.subject_registry import SubjectRegistry

MEMORY_UNREGISTERED_REPLY = (
    "Este servidor no está registrado para ninguna materia; no puedo acceder a tu memoria."
)
NO_MEMORY_REPLY = (
    "No tengo memoria guardada tuya para esta materia. Solo guardo un resumen "
    "mínimo de tus sesiones recientes, nunca tus mensajes completos."
)
MEMORY_CLEARED_REPLY = (
    "Listo: borré tu memoria de esta materia. La próxima conversación arranca de cero."
)
PROFILE_RESET_REPLY = (
    "Listo: restablecí tu perfil para esta materia a los valores por defecto "
    "(incluye tus preferencias de seguimiento por DM)."
)


class MemoryCommandGateway:
    """Handle /mi-historial, /borrar-historial, and /restablecer-perfil.

    Replies are returned to the interaction glue for an ephemeral response:
    a student's memory summary is personal and must not be published to the
    channel. Only the requesting student's own partition is ever touched.
    """

    def __init__(
        self,
        *,
        subject_registry: SubjectRegistry,
        memory_store: MemoryStore,
        follow_up_store: FollowUpStore,
    ) -> None:
        self._subject_registry = subject_registry
        self._memory_store = memory_store
        self._follow_up_store = follow_up_store

    async def handle_mi_historial(self, *, guild_id: str | None, user_id: str) -> str:
        subject_id = await self._resolve_subject(guild_id)
        if subject_id is None:
            return MEMORY_UNREGISTERED_REPLY
        snapshot = await self._memory_store.load_stm(user_id=UserId(user_id), subject_id=subject_id)
        if snapshot is None:
            return NO_MEMORY_REPLY
        return _summary_reply(snapshot)

    async def handle_borrar_historial(self, *, guild_id: str | None, user_id: str) -> str:
        subject_id = await self._resolve_subject(guild_id)
        if subject_id is None:
            return MEMORY_UNREGISTERED_REPLY
        await self._memory_store.clear_stm(user_id=UserId(user_id), subject_id=subject_id)
        return MEMORY_CLEARED_REPLY

    async def handle_restablecer_perfil(self, *, guild_id: str | None, user_id: str) -> str:
        subject_id = await self._resolve_subject(guild_id)
        if subject_id is None:
            return MEMORY_UNREGISTERED_REPLY
        await self._follow_up_store.reset_preferences(
            user_id=UserId(user_id), subject_id=subject_id
        )
        return PROFILE_RESET_REPLY

    async def _resolve_subject(self, guild_id: str | None) -> SubjectId | None:
        if guild_id is None:
            return None
        return await self._subject_registry.subject_for_guild(GuildId(guild_id))


def _summary_reply(snapshot: StmSnapshot) -> str:
    lines = ["Esto es lo que recuerdo de vos en esta materia:"]
    if snapshot.active_intent:
        lines.append(f"- Último tema de consulta: {snapshot.active_intent}")
    if snapshot.active_specialist is not None:
        specialist_names = {
            "a2": "tutoría pedagógica",
            "a3": "consultas administrativas",
            "a5": "feedback de la cursada",
        }
        label = specialist_names.get(
            snapshot.active_specialist.value, snapshot.active_specialist.value
        )
        lines.append(f"- Conversación activa: {label}")
    if snapshot.last_turn_at is not None:
        lines.append(
            f"- Última interacción: {snapshot.last_turn_at.strftime('%Y-%m-%d %H:%M')} UTC"
        )
    if len(lines) == 1:
        return NO_MEMORY_REPLY
    lines.append("Podés borrar esto cuando quieras con /borrar-historial.")
    return "\n".join(lines)
