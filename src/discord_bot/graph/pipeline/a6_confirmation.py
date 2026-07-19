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
    ConfigStoreFieldAvailable,
    ConfigStoreFieldValue,
    ConfigUpdateConfirmationRequest,
    ConfigUpdateConfirmed,
    ConfigUpdateDraftCreated,
    ConfigUpdateDraftFieldStatus,
    ConfigUpdateDraftNotFound,
    ConfigUpdatePublishedField,
    TeacherIngestRejected,
    TeacherIngestRequest,
    TeacherIngestResult,
    TeacherIngestUnavailable,
)
from discord_bot.domain.models import ConfigUpdateDraftId
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.config_store_writer import (
    ConfigStoreFieldPublished,
    ConfigStoreWriter,
)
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
    """Trusted per-invoke values and collaborators; never checkpointed."""

    request: TeacherIngestRequest | ConfigUpdateConfirmationRequest
    now: datetime
    curator: A6KnowledgeCurator
    config_store: ConfigStore
    config_store_writer: ConfigStoreWriter


type A6TerminalReason = Literal["completed", "expired"]


class A6ConfirmationState(TypedDict, total=False):
    """Checkpointed A6 draft state."""

    draft_id: ConfigUpdateDraftId
    result: TeacherIngestResult
    resume_fields: tuple[str, ...]
    just_published: tuple[ConfigUpdatePublishedField, ...]
    just_stale: tuple[ConfigStoreField, ...]
    not_confirmable: tuple[ConfigStoreField, ...]
    writer_unavailable: bool
    rejection: TeacherIngestRejected | None
    subject_mismatch: bool
    terminal_reason: A6TerminalReason | None


async def extract_config_update(
    state: A6ConfirmationState,
    runtime: Runtime[A6ConfirmationContext],
) -> dict[str, Any]:
    """Extract the initial typed draft using the pre-minted identity."""
    request = runtime.context.request
    if not isinstance(request, TeacherIngestRequest):
        return {}
    result = await runtime.context.curator.extract_config_update(
        request=request,
        draft_id=state["draft_id"],
        created_at=runtime.context.now,
    )
    return {"result": result}


def _after_extraction(state: A6ConfirmationState) -> str:
    return "pause" if isinstance(state.get("result"), ConfigUpdateDraftCreated) else END


async def pause_for_confirmation(state: A6ConfirmationState) -> dict[str, Any]:
    """Pause with the current review payload until a teacher resumes the thread."""
    result = state.get("result")
    if not isinstance(result, ConfigUpdateDraftCreated):
        return {}
    resumed = interrupt(
        {
            "draft_id": str(result.draft.draft_id),
            "subject_id": str(result.draft.subject_id),
            "created_at": result.draft.created_at.isoformat(),
            "expires_at": result.draft.expires_at.isoformat(),
            "pending": [
                field.field.value
                for field in result.draft.fields
                if field.status is ConfigUpdateDraftFieldStatus.PENDING
            ],
            "published": [
                field.field.value
                for field in result.draft.fields
                if field.status is ConfigUpdateDraftFieldStatus.CONFIRMED
            ],
            "stale": [
                field.field.value
                for field in result.draft.fields
                if field.status is ConfigUpdateDraftFieldStatus.STALE
            ],
            "writer_unavailable": state.get("writer_unavailable", False),
            "rejection_reason": (
                rejection.reason.value if (rejection := state.get("rejection")) else None
            ),
            "subject_mismatch": state.get("subject_mismatch", False),
        }
    )
    confirm = resumed.get("confirm", ()) if isinstance(resumed, dict) else ()
    return {"resume_fields": tuple(str(field) for field in confirm)}


async def guard_resume(
    state: A6ConfirmationState,
    runtime: Runtime[A6ConfirmationContext],
) -> dict[str, Any]:
    """Expire first, then re-assert subject, role, and surface on every resume."""
    result = state.get("result")
    request = runtime.context.request
    if not isinstance(result, ConfigUpdateDraftCreated) or not isinstance(
        request, ConfigUpdateConfirmationRequest
    ):
        return {"terminal_reason": "expired"}
    if runtime.context.now - result.draft.created_at > DRAFT_TTL:
        return {"terminal_reason": "expired"}
    if request.subject_id != result.draft.subject_id:
        return {
            "subject_mismatch": True,
            "rejection": None,
            "resume_fields": (),
            "terminal_reason": None,
        }
    rejection = authorize_teacher_ingest(role=request.role, surface=request.surface)
    if rejection is not None:
        return {
            "subject_mismatch": False,
            "rejection": rejection,
            "resume_fields": (),
            "terminal_reason": None,
        }
    return {
        "subject_mismatch": False,
        "rejection": None,
        "terminal_reason": None,
    }


def _after_resume_guard(state: A6ConfirmationState) -> str:
    if state.get("terminal_reason") == "expired":
        return END
    if state.get("subject_mismatch") or state.get("rejection") is not None:
        return "pause"
    return "publish"


async def publish_confirmed_fields(
    state: A6ConfirmationState,
    runtime: Runtime[A6ConfirmationContext],
) -> dict[str, Any]:
    """Publish requested pending fields and freeze stale fields in draft state."""
    result = state.get("result")
    if not isinstance(result, ConfigUpdateDraftCreated):
        return {"terminal_reason": "completed"}

    try:
        requested = tuple(ConfigStoreField(name) for name in state.get("resume_fields", ()))
    except ValueError:
        requested = ()
    by_field = {candidate.field: candidate for candidate in result.draft.fields}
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
            subject_id=result.draft.subject_id,
            field=field,
        )
        if isinstance(current, ConfigStoreFieldAvailable):
            current_version = current.source_version
        else:
            current_version = None
        if current_version != candidate.observed_source_version:
            by_field[field] = replace(candidate, status=ConfigUpdateDraftFieldStatus.STALE)
            stale.append(field)
            continue
        write = await runtime.context.config_store_writer.publish_field(
            subject_id=result.draft.subject_id,
            field=field,
            value=_checkpoint_field_value(candidate.proposed_value),
        )
        if not isinstance(write, ConfigStoreFieldPublished):
            writer_unavailable = True
            break
        by_field[field] = replace(candidate, status=ConfigUpdateDraftFieldStatus.CONFIRMED)
        published.append(
            ConfigUpdatePublishedField(field=field, source_version=write.source_version)
        )

    fields = tuple(by_field[candidate.field] for candidate in result.draft.fields)
    updated_result = replace(result, draft=replace(result.draft, fields=fields))
    pending = any(candidate.status is ConfigUpdateDraftFieldStatus.PENDING for candidate in fields)
    return {
        "result": updated_result,
        "just_published": tuple(published),
        "just_stale": tuple(stale),
        "not_confirmable": tuple(not_confirmable),
        "writer_unavailable": writer_unavailable,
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
                    request=request,
                    now=now,
                    curator=self._curator,
                    config_store=self._config_store,
                    config_store_writer=self._config_store_writer,
                ),
            ),
        )
        result = final["result"]
        if isinstance(result, ConfigUpdateDraftCreated):
            await self._index.put(
                subject_id=request.subject_id,
                draft_id=draft_id,
                created_at=now,
            )
            return result
        await self._saver.adelete_thread(thread_id)
        return result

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
                    request=request,
                    now=self._now(),
                    curator=self._curator,
                    config_store=self._config_store,
                    config_store_writer=self._config_store_writer,
                ),
            ),
        )
        if final.get("terminal_reason") in {"completed", "expired"}:
            await self._saver.adelete_thread(thread_id)
            await self._index.delete(
                subject_id=indexed.subject_id,
                draft_id=request.draft_id,
            )
        if final.get("terminal_reason") == "expired" or final.get("subject_mismatch"):
            return _draft_not_found()
        rejection = final.get("rejection")
        if rejection is not None:
            return rejection
        published = final.get("just_published", ())
        if final.get("writer_unavailable"):
            return TeacherIngestUnavailable(body=writer_unavailable_body(published=published))
        stale = final.get("just_stale", ())
        not_confirmable = final.get("not_confirmable", ())
        return ConfigUpdateConfirmed(
            published=published,
            stale=stale,
            not_confirmable=not_confirmable,
            body=confirmed_body(
                published=published,
                stale=stale,
                not_confirmable=not_confirmable,
            ),
        )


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
