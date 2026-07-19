"""Minimal Store index for paused A6 confirmation threads."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from langgraph.store.base import BaseStore

from discord_bot.domain.models import (
    ConfigUpdateDraftId,
    SubjectId,
)
from discord_bot.graph.memory.session_memory import search_all

_DRAFT_ROOT = "a6_draft"
_INDEX_KEY = "draft"


def a6_confirmation_thread_id(subject_id: SubjectId, draft_id: ConfigUpdateDraftId) -> str:
    """Return the shared-checkpointer thread id for one A6 draft."""
    return f"a6cfg:{subject_id}:{draft_id}"


@dataclass(frozen=True, slots=True)
class A6DraftRef:
    """Typed coordinates and deadline source for one indexed A6 draft."""

    subject_id: SubjectId
    draft_id: ConfigUpdateDraftId
    created_at: datetime


class A6DraftIndex:
    """Locate paused A6 drafts without inspecting checkpoint internals."""

    def __init__(self, store: BaseStore) -> None:
        self._store = store

    async def put(
        self,
        *,
        subject_id: SubjectId,
        draft_id: ConfigUpdateDraftId,
        created_at: datetime,
    ) -> None:
        await self._store.aput(
            _namespace(subject_id, draft_id),
            _INDEX_KEY,
            {"created_at": created_at.isoformat()},
        )

    async def get(
        self, *, subject_id: SubjectId, draft_id: ConfigUpdateDraftId
    ) -> A6DraftRef | None:
        item = await self._store.aget(_namespace(subject_id, draft_id), _INDEX_KEY)
        if item is None:
            return None
        return _ref_from_item(
            namespace=item.namespace,
            key=item.key,
            value=item.value,
        )

    async def find(self, *, draft_id: ConfigUpdateDraftId) -> A6DraftRef | None:
        """Resolve a globally unique draft id without trusting a claimed subject."""
        matches = tuple(ref for ref in await self.list_refs() if ref.draft_id == draft_id)
        if len(matches) != 1:
            return None
        return matches[0]

    async def delete(self, *, subject_id: SubjectId, draft_id: ConfigUpdateDraftId) -> None:
        await self._store.adelete(_namespace(subject_id, draft_id), _INDEX_KEY)

    async def list_refs(self) -> tuple[A6DraftRef, ...]:
        refs: list[A6DraftRef] = []
        for item in await search_all(self._store, (_DRAFT_ROOT,)):
            ref = _ref_from_item(
                namespace=item.namespace,
                key=item.key,
                value=item.value,
            )
            if ref is not None:
                refs.append(ref)
        return tuple(refs)


def _namespace(subject_id: SubjectId, draft_id: ConfigUpdateDraftId) -> tuple[str, str, str]:
    return (_DRAFT_ROOT, str(subject_id), str(draft_id))


def _ref_from_item(
    *, namespace: tuple[str, ...], key: str, value: dict[str, Any]
) -> A6DraftRef | None:
    if len(namespace) != 3 or namespace[0] != _DRAFT_ROOT or key != _INDEX_KEY:
        return None
    created_at = value.get("created_at")
    if not isinstance(created_at, str):
        return None
    return A6DraftRef(
        subject_id=SubjectId(namespace[1]),
        draft_id=ConfigUpdateDraftId(namespace[2]),
        created_at=datetime.fromisoformat(created_at),
    )
