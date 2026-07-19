"""Durable A6 configuration confirmation flow."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.store.base import BaseStore
from langgraph.types import Command, interrupt

from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigStoreFieldValue,
    ConfigUpdateConfirmationRequest,
    ConfigUpdateConfirmed,
    ConfigUpdateDraftCreated,
    ConfigUpdateDraftFieldStatus,
    ConfigUpdateDraftNotFound,
    ConfigUpdatePublishedField,
    TeacherIngestRequest,
    TeacherIngestResult,
    TeacherIngestUnavailable,
)
from discord_bot.domain.models import ConfigUpdateDraftId
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.config_store_writer import ConfigStoreWriter
from discord_bot.graph.agents.a6_curator import (
    DRAFT_TTL,
    A6KnowledgeCurator,
    authorize_teacher_ingest,
    confirmed_body,
    writer_unavailable_body,
)
from discord_bot.graph.memory.a6_draft_index import (
    A6DraftIndex,
    a6_confirmation_thread_id,
)


def _default_draft_id() -> ConfigUpdateDraftId:
    return ConfigUpdateDraftId(uuid.uuid4().hex[:12])


@dataclass(frozen=True, slots=True)
class A6ConfirmationContext:
    """Trusted per-invoke values and collaborators; never checkpointed.

    Start and resume use path-specific request channels so nodes see a single
    concrete type without probing a shared union.
    """

    now: datetime
    curator: A6KnowledgeCurator
    config_store: ConfigStore
    config_store_writer: ConfigStoreWriter
    start_request: TeacherIngestRequest | None = None
    resume_request: ConfigUpdateConfirmationRequest | None = None


type A6TerminalReason = Literal["completed", "expired"]


class A6ConfirmationState(TypedDict, total=False):
    """Checkpointed A6 draft state."""

    draft_id: ConfigUpdateDraftId
    draft: ConfigUpdateDraftCreated | None
    resume_fields: tuple[str, ...]
    outcome: TeacherIngestResult | None
    terminal_reason: A6TerminalReason | None


async def extract_config_update(
    state: A6ConfirmationState,
    runtime: Runtime[A6ConfirmationContext],
) -> dict[str, Any]:
    """Extract the initial typed draft using the pre-minted identity."""
    request = runtime.context.start_request
    if request is None:
        return {}
    extracted = await runtime.context.curator.extract_config_update(
        request=request,
        draft_id=state["draft_id"],
        created_at=runtime.context.now,
    )
    if isinstance(extracted, ConfigUpdateDraftCreated):
        return {"draft": extracted}
    return {"outcome": extracted}


def _after_extraction(state: A6ConfirmationState) -> str:
    return "pause" if state.get("draft") is not None else END


async def pause_for_confirmation(state: A6ConfirmationState) -> dict[str, Any]:
    """Pause with the current review payload until a teacher resumes the thread."""
    created = state.get("draft")
    if created is None:
        return {}
    resumed = interrupt(
        {
            "draft_id": str(created.draft.draft_id),
            "subject_id": str(created.draft.subject_id),
            "created_at": created.draft.created_at.isoformat(),
            "expires_at": created.draft.expires_at.isoformat(),
            "pending": [
                field.field.value
                for field in created.draft.fields
                if field.status is ConfigUpdateDraftFieldStatus.PENDING
            ],
            "published": [
                field.field.value
                for field in created.draft.fields
                if field.status is ConfigUpdateDraftFieldStatus.CONFIRMED
            ],
            "stale": [
                field.field.value
                for field in created.draft.fields
                if field.status is ConfigUpdateDraftFieldStatus.STALE
            ],
        }
    )
    confirm = resumed.get("confirm", ()) if isinstance(resumed, dict) else ()
    return {"resume_fields": tuple(str(field) for field in confirm)}


async def guard_resume(
    state: A6ConfirmationState,
    runtime: Runtime[A6ConfirmationContext],
) -> dict[str, Any]:
    """Expire first, then re-assert subject, role, and surface on every resume."""
    created = state.get("draft")
    request = runtime.context.resume_request
    if created is None or request is None:
        return {"terminal_reason": "expired", "outcome": _draft_not_found()}
    if runtime.context.now - created.draft.created_at > DRAFT_TTL:
        return {"terminal_reason": "expired", "outcome": _draft_not_found()}
    if request.subject_id != created.draft.subject_id:
        return {
            "outcome": _draft_not_found(),
            "resume_fields": (),
            "terminal_reason": None,
        }
    rejection = authorize_teacher_ingest(role=request.role, surface=request.surface)
    if rejection is not None:
        return {
            "outcome": rejection,
            "resume_fields": (),
            "terminal_reason": None,
        }
    return {
        "outcome": None,
        "terminal_reason": None,
    }


def _after_resume_guard(state: A6ConfirmationState) -> str:
    if state.get("terminal_reason") == "expired":
        return END
    if state.get("outcome") is not None:
        return "pause"
    return "publish"


async def publish_confirmed_fields(
    state: A6ConfirmationState,
    runtime: Runtime[A6ConfirmationContext],
) -> dict[str, Any]:
    """Publish requested pending fields and freeze stale fields in draft state."""
    created = state.get("draft")
    if created is None:
        return {"terminal_reason": "completed", "outcome": _draft_not_found()}

    try:
        requested = tuple(ConfigStoreField(name) for name in state.get("resume_fields", ()))
    except ValueError:
        requested = ()
    by_field = {candidate.field: candidate for candidate in created.draft.fields}
    published: list[ConfigUpdatePublishedField] = []
    stale: list[ConfigStoreField] = []
    not_confirmable: list[ConfigStoreField] = []
    writer_unavailable = False

    for field in requested:
        candidate = by_field.get(field)
        if candidate is None or candidate.status is not ConfigUpdateDraftFieldStatus.PENDING:
            not_confirmable.append(field)
            continue
        current = await runtime.context.config_store.get_field(
            subject_id=created.draft.subject_id,
            field=field,
        )
        published_current = current.published()
        current_version = None if published_current is None else published_current[1]
        if current_version != candidate.observed_source_version:
            by_field[field] = replace(candidate, status=ConfigUpdateDraftFieldStatus.STALE)
            stale.append(field)
            continue
        write = await runtime.context.config_store_writer.publish_field(
            subject_id=created.draft.subject_id,
            field=field,
            value=_checkpoint_field_value(candidate.proposed_value),
        )
        published_version = write.published_version()
        if published_version is None:
            writer_unavailable = True
            break
        by_field[field] = replace(candidate, status=ConfigUpdateDraftFieldStatus.CONFIRMED)
        published.append(ConfigUpdatePublishedField(field=field, source_version=published_version))

    fields = tuple(by_field[candidate.field] for candidate in created.draft.fields)
    updated = replace(created, draft=replace(created.draft, fields=fields))
    pending = any(candidate.status is ConfigUpdateDraftFieldStatus.PENDING for candidate in fields)
    published_tuple = tuple(published)
    stale_tuple = tuple(stale)
    not_confirmable_tuple = tuple(not_confirmable)
    if writer_unavailable:
        outcome: TeacherIngestResult = TeacherIngestUnavailable(
            body=writer_unavailable_body(published=published_tuple)
        )
    else:
        outcome = ConfigUpdateConfirmed(
            published=published_tuple,
            stale=stale_tuple,
            not_confirmable=not_confirmable_tuple,
            body=confirmed_body(
                published=published_tuple,
                stale=stale_tuple,
                not_confirmable=not_confirmable_tuple,
            ),
        )
    return {
        "draft": updated,
        "outcome": outcome,
        "terminal_reason": "completed" if not pending and not writer_unavailable else None,
    }


def _after_publish(state: A6ConfirmationState) -> str:
    return END if state.get("terminal_reason") == "completed" else "pause"


def build_a6_confirmation_graph(
    checkpointer: BaseCheckpointSaver[Any],
) -> CompiledStateGraph[
    A6ConfirmationState,
    A6ConfirmationContext,
    A6ConfirmationState,
    A6ConfirmationState,
]:
    """Compile A6's top-level durable confirmation graph."""
    graph: StateGraph[
        A6ConfirmationState,
        A6ConfirmationContext,
        A6ConfirmationState,
        A6ConfirmationState,
    ] = StateGraph(A6ConfirmationState, context_schema=A6ConfirmationContext)
    graph.add_node("extract", extract_config_update)
    graph.add_node("pause", pause_for_confirmation)
    graph.add_node("resume_guard", guard_resume)
    graph.add_node("publish", publish_confirmed_fields)
    graph.add_edge(START, "extract")
    graph.add_conditional_edges("extract", _after_extraction, ["pause", END])
    graph.add_edge("pause", "resume_guard")
    graph.add_conditional_edges("resume_guard", _after_resume_guard, ["pause", "publish", END])
    graph.add_conditional_edges("publish", _after_publish, ["pause", END])
    return graph.compile(checkpointer=checkpointer)


class A6ConfirmationRunner:
    """Start and resume one checkpoint-backed A6 configuration draft."""

    def __init__(
        self,
        *,
        saver: BaseCheckpointSaver[Any],
        store: BaseStore,
        curator: A6KnowledgeCurator,
        config_store: ConfigStore,
        config_store_writer: ConfigStoreWriter,
        now: Callable[[], datetime] | None = None,
        draft_id_factory: Callable[[], ConfigUpdateDraftId] | None = None,
    ) -> None:
        self._saver = saver
        self._graph = build_a6_confirmation_graph(saver)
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
        return final.get("outcome") or _draft_not_found()

    async def resume(self, *, request: ConfigUpdateConfirmationRequest) -> TeacherIngestResult:
        """Resume one paused confirmation draft."""
        indexed = await self._index.find(draft_id=request.draft_id)
        if indexed is None:
            return _draft_not_found()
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
        return final.get("outcome") or _draft_not_found()


def _checkpoint_field_value(value: object) -> ConfigStoreFieldValue:
    """Restore tuple field values that msgpack may have decoded as lists."""
    if isinstance(value, list):
        return tuple(cast(list[ActiveEvaluable], value))
    return cast(ConfigStoreFieldValue, value)


def _config(thread_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": thread_id}}


def _draft_not_found() -> ConfigUpdateDraftNotFound:
    return ConfigUpdateDraftNotFound(
        body=(
            "No hay un borrador pendiente con ese identificador para esta materia "
            "(puede haber expirado a las 24 horas). Volvé a enviar /actualizar-catedra."
        )
    )
