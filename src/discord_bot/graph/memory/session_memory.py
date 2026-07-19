"""Session pointer + LTM close-facts + the shared close_session unit (ADR-0004 §1).

Backed by an injected langgraph ``BaseStore`` + ``BaseCheckpointSaver``. STM itself
lives on the checkpointer thread; only the out-of-band fields needed to decide
reuse-vs-close (mirrored on the session pointer) and the topic-only LTM close-facts
live on the Store.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore, Item

from discord_bot.domain.memory_visibility import memory_origin_is_visible
from discord_bot.domain.models import (
    OriginVisibility,
    SubjectId,
    UserId,
)
from discord_bot.domain.session_resolver import SessionPointer
from discord_bot.domain.turn import StmSnapshot

_SESSION_NS = "session"
_LTM_NS = "ltm"
_POINTER_KEY = "pointer"
_SEARCH_PAGE = 100


def session_thread_id(user_id: UserId, subject_id: SubjectId, session_token: str) -> str:
    """The checkpointer thread that holds one session's STM."""
    return f"{user_id}:{subject_id}:{session_token}"


async def search_all(store: BaseStore, prefix: tuple[str, ...]) -> list[Item]:
    """Paginate a prefix search fully — ``asearch`` defaults to ``limit=10``."""
    items: list[Item] = []
    offset = 0
    while True:
        page = await store.asearch(prefix, limit=_SEARCH_PAGE, offset=offset)
        items.extend(page)
        if len(page) < _SEARCH_PAGE:
            return items
        offset += _SEARCH_PAGE


@dataclass(frozen=True, slots=True)
class SessionPointerRef:
    """Typed coordinates for one pointer in the Store session namespace."""

    user_id: UserId
    subject_id: SubjectId


@dataclass(frozen=True, slots=True)
class ContinuityTopic:
    """One reusable topic with the visibility of the turn that produced it."""

    topic: str
    origin_visibility: OriginVisibility


class SessionMemory:
    """Session pointer + LTM close-facts + STM read over a langgraph Store + checkpointer."""

    def __init__(self, *, store: BaseStore, saver: BaseCheckpointSaver[Any]) -> None:
        self._store = store
        self._saver = saver

    # --- session pointer -----------------------------------------------------

    async def get_pointer(self, *, user_id: UserId, subject_id: SubjectId) -> SessionPointer | None:
        item = await self._store.aget(_pointer_ns(user_id, subject_id), _POINTER_KEY)
        return None if item is None else _pointer_from_value(item.value)

    async def put_pointer(
        self, *, user_id: UserId, subject_id: SubjectId, pointer: SessionPointer
    ) -> None:
        await self._store.aput(
            _pointer_ns(user_id, subject_id), _POINTER_KEY, _pointer_to_value(pointer)
        )

    async def delete_pointer(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        await self._store.adelete(_pointer_ns(user_id, subject_id), _POINTER_KEY)

    async def list_pointer_refs(self) -> tuple[SessionPointerRef, ...]:
        """List every valid session-pointer coordinate across subjects and users."""
        refs: list[SessionPointerRef] = []
        for item in await search_all(self._store, (_SESSION_NS,)):
            if len(item.namespace) != 3 or item.key != _POINTER_KEY:
                continue
            refs.append(
                SessionPointerRef(
                    user_id=UserId(item.namespace[1]),
                    subject_id=SubjectId(item.namespace[2]),
                )
            )
        return tuple(refs)

    # --- long-term memory ----------------------------------------------------

    async def record_close_fact(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        topic: str,
        session_closed_at: datetime,
        origin_visibility: OriginVisibility,
    ) -> None:
        """Store one topic-only close-fact, keyed (idempotently) by session_closed_at."""
        closed_iso = session_closed_at.isoformat()
        await self._store.aput(
            _ltm_ns(subject_id, user_id),
            closed_iso,
            {
                "topic": topic,
                "session_closed_at": closed_iso,
                "origin_visibility": origin_visibility.value,
            },
        )

    async def latest_continuity(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        target_visibility: OriginVisibility,
    ) -> ContinuityTopic | None:
        """Most recent close-fact visible on the target surface, or None."""
        items = await search_all(self._store, _ltm_ns(subject_id, user_id))
        visible = [
            item
            for item in items
            if memory_origin_is_visible(
                origin_visibility=OriginVisibility(item.value["origin_visibility"]),
                target_visibility=target_visibility,
            )
        ]
        if not visible:
            return None
        latest = max(visible, key=lambda item: str(item.value.get("session_closed_at", "")))
        topic = latest.value.get("topic")
        if not topic:
            return None
        return ContinuityTopic(
            topic=str(topic),
            origin_visibility=OriginVisibility(latest.value["origin_visibility"]),
        )

    async def latest_topic(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        target_visibility: OriginVisibility,
    ) -> str | None:
        """Return only the latest visible topic for history/read-model callers."""
        continuity = await self.latest_continuity(
            user_id=user_id,
            subject_id=subject_id,
            target_visibility=target_visibility,
        )
        return continuity.topic if continuity is not None else None

    async def clear_ltm(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        for item in await search_all(self._store, _ltm_ns(subject_id, user_id)):
            await self._store.adelete(item.namespace, item.key)

    # --- STM read (for /mi-historial) ---------------------------------------

    async def read_stm(
        self, *, user_id: UserId, subject_id: SubjectId, session_token: str
    ) -> StmSnapshot | None:
        """Read the session thread's latest STM snapshot, or None when absent."""
        config: RunnableConfig = {
            "configurable": {"thread_id": session_thread_id(user_id, subject_id, session_token)}
        }
        checkpoint_tuple = await self._saver.aget_tuple(config)
        if checkpoint_tuple is None:
            return None
        stm = checkpoint_tuple.checkpoint["channel_values"].get("stm")
        return cast("StmSnapshot | None", stm)

    # --- composite units -----------------------------------------------------

    async def close_session(
        self, *, user_id: UserId, subject_id: SubjectId, pointer: SessionPointer
    ) -> None:
        """Stabilize marker, then fact -> thread -> pointer (pointer deleted last).

        Topic-conditional (fact only when an active_intent exists) and idempotent by
        the stable session_closed_at key. If the fact-write raises, nothing is deleted.
        Shared verbatim with the retention sweep (#131).
        """
        # Persist the reconciled close marker first so a final pointer-delete failure
        # retries with the same fact key even after the checkpoint is gone.
        await self.put_pointer(user_id=user_id, subject_id=subject_id, pointer=pointer)
        if pointer.active_intent:
            await self.record_close_fact(
                user_id=user_id,
                subject_id=subject_id,
                topic=pointer.active_intent,
                session_closed_at=pointer.last_turn_at,
                origin_visibility=pointer.origin_visibility,
            )
        await self._saver.adelete_thread(
            session_thread_id(user_id, subject_id, pointer.session_token)
        )
        await self.delete_pointer(user_id=user_id, subject_id=subject_id)

    async def delete_thread(
        self, *, user_id: UserId, subject_id: SubjectId, session_token: str
    ) -> None:
        """Drop one session's checkpoint thread (no pointer/LTM change)."""
        await self._saver.adelete_thread(session_thread_id(user_id, subject_id, session_token))

    async def clear_session(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        """Wipe STM thread + pointer + LTM for one subject — no close-fact ("clear my memory")."""
        pointer = await self.get_pointer(user_id=user_id, subject_id=subject_id)
        if pointer is not None:
            await self._saver.adelete_thread(
                session_thread_id(user_id, subject_id, pointer.session_token)
            )
            await self.delete_pointer(user_id=user_id, subject_id=subject_id)
        await self.clear_ltm(user_id=user_id, subject_id=subject_id)


def _pointer_ns(user_id: UserId, subject_id: SubjectId) -> tuple[str, str, str]:
    return (_SESSION_NS, str(user_id), str(subject_id))


def _ltm_ns(subject_id: SubjectId, user_id: UserId) -> tuple[str, str, str]:
    # Literal "ltm" root keeps LTM namespaces from ever colliding with the pointer
    # ("session", …) or DM-binding ("dm_binding", …) roots when a subject_id happens
    # to slugify to one of those reserved words (ADR §5 own-partition isolation).
    return (_LTM_NS, str(subject_id), str(user_id))


def _pointer_to_value(pointer: SessionPointer) -> dict[str, Any]:
    return {
        "session_token": pointer.session_token,
        "last_turn_at": pointer.last_turn_at.isoformat(),
        "active_intent": pointer.active_intent,
        "origin_visibility": pointer.origin_visibility.value,
    }


def _pointer_from_value(value: dict[str, Any]) -> SessionPointer:
    return SessionPointer(
        session_token=value["session_token"],
        last_turn_at=datetime.fromisoformat(value["last_turn_at"]),
        active_intent=value.get("active_intent"),
        origin_visibility=OriginVisibility(value["origin_visibility"]),
    )
