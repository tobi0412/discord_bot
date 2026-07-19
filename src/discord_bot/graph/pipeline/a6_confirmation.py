"""Start/resume lifecycle wrapper for the durable A6 confirmation graph."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore
from langgraph.types import Command

from discord_bot.domain.config_update import (
    ConfigUpdateConfirmationRequest,
    TeacherIngestRequest,
    TeacherIngestResult,
)
from discord_bot.domain.models import ConfigUpdateDraftId
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.config_store_writer import ConfigStoreWriter
from discord_bot.graph.agents.a6_curator import (
    A6ConfirmationContext,
    A6ConfirmationState,
    A6Curator,
    build_a6_confirmation_graph,
    build_a6_graph,
)
from discord_bot.graph.agents.a6_curator.prompts import draft_not_found
from discord_bot.graph.memory.a6_draft_index import (
    A6DraftIndex,
    a6_confirmation_thread_id,
)

__all__ = [
    "A6ConfirmationContext",
    "A6ConfirmationRunner",
    "A6ConfirmationState",
    "build_a6_confirmation_graph",
    "build_a6_graph",
]


def _default_draft_id() -> ConfigUpdateDraftId:
    return ConfigUpdateDraftId(uuid.uuid4().hex[:12])


class A6ConfirmationRunner:
    """Start and resume one checkpoint-backed A6 configuration draft."""

    def __init__(
        self,
        *,
        saver: BaseCheckpointSaver[Any],
        store: BaseStore,
        curator: A6Curator,
        config_store: ConfigStore,
        config_store_writer: ConfigStoreWriter,
        now: Callable[[], datetime] | None = None,
        draft_id_factory: Callable[[], ConfigUpdateDraftId] | None = None,
    ) -> None:
        self._saver = saver
        self._graph = build_a6_graph(saver)
        self._index = A6DraftIndex(store)
        self._curator = curator
        self._config_store = config_store
        self._config_store_writer = config_store_writer
        self._now = now or (lambda: datetime.now(UTC))
        self._draft_id_factory = draft_id_factory or _default_draft_id

    async def start(self, *, request: TeacherIngestRequest) -> TeacherIngestResult:
        """Create and pause one confirmation draft."""
        draft_id = self._draft_id_factory()
        now = self._now()
        thread_id = a6_confirmation_thread_id(request.subject_id, draft_id)
        final = cast(
            A6ConfirmationState,
            await self._graph.ainvoke(
                {"draft_id": draft_id},
                config=_config(thread_id),
                context=A6ConfirmationContext(
                    now=now,
                    curator=self._curator,
                    config_store=self._config_store,
                    config_store_writer=self._config_store_writer,
                    start_request=request,
                ),
            ),
        )
        created = final.get("draft")
        if created is not None:
            await self._index.put(
                subject_id=request.subject_id,
                draft_id=draft_id,
                created_at=now,
            )
            return created
        await self._saver.adelete_thread(thread_id)
        return final.get("outcome") or draft_not_found()

    async def resume(self, *, request: ConfigUpdateConfirmationRequest) -> TeacherIngestResult:
        """Resume one paused confirmation draft."""
        indexed = await self._index.find(draft_id=request.draft_id)
        if indexed is None:
            return draft_not_found()
        thread_id = a6_confirmation_thread_id(indexed.subject_id, request.draft_id)
        final = cast(
            A6ConfirmationState,
            await self._graph.ainvoke(
                Command(resume={"confirm": [field.value for field in request.fields]}),
                config=_config(thread_id),
                context=A6ConfirmationContext(
                    now=self._now(),
                    curator=self._curator,
                    config_store=self._config_store,
                    config_store_writer=self._config_store_writer,
                    resume_request=request,
                ),
            ),
        )
        if final.get("terminal_reason") in {"completed", "expired"}:
            await self._saver.adelete_thread(thread_id)
            await self._index.delete(
                subject_id=indexed.subject_id,
                draft_id=request.draft_id,
            )
        return final.get("outcome") or draft_not_found()


def _config(thread_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": thread_id}}
