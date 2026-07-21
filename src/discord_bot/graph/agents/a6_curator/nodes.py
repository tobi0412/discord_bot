"""A6 curator behavior and durable confirmation graph nodes."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime
from typing import Any, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from discord_bot.application.kb_indexing import embed_material_chunks
from discord_bot.domain.config_operations import (
    ActivarEvaluableOp,
    ActualizarModalidadOp,
    ActualizarReglasOp,
    AgregarFechaOp,
    ConfigOperation,
    DesactivarEvaluableOp,
    apply_operations_to_published,
)
from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigStoreFieldValue,
    ConfigUpdateConfirmed,
    ConfigUpdateDraft,
    ConfigUpdateDraftCreated,
    ConfigUpdateDraftField,
    ConfigUpdateDraftFieldStatus,
    ConfigUpdateFieldProposal,
    ConfigUpdateNoConfirmableFields,
    ConfigUpdatePublishedField,
    KbMaterialIngested,
    TeacherIngestRejected,
    TeacherIngestRejectionReason,
    TeacherIngestRequest,
    TeacherIngestResult,
    TeacherIngestUnavailable,
)
from discord_bot.domain.config_update_extraction import resolve_source_fragment
from discord_bot.domain.kb import (
    KbMaterial,
    VectorUpserted,
)
from discord_bot.domain.kb_label_match import labels_missing_from_kb
from discord_bot.domain.models import (
    ConfigUpdateDraftId,
    DiscordSurface,
    ParticipantRole,
    SourceVersion,
    SubjectId,
)
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.embedding_client import TextEmbeddingClient
from discord_bot.domain.ports.kb_store import KbMaterialWritten, KbStore
from discord_bot.domain.ports.vector_store import VectorStore
from discord_bot.graph.agents.a6_curator.prompts import (
    EMPTY_MATERIAL_BODY,
    EXTRACTION_SYSTEM,
    KB_UNAVAILABLE_BODY,
    NO_FIELDS_BODY,
    UNAUTHORIZED_BODY,
    UNAVAILABLE_BODY,
    WRONG_SURFACE_BODY,
    confirmed_body,
    draft_created_body,
    draft_not_found,
    material_ingested_body,
    published_field_summary,
    remaining_pending_fields,
    writer_unavailable_body,
)
from discord_bot.graph.agents.a6_curator.state import (
    DRAFT_TTL,
    A6ConfirmationContext,
    A6ConfirmationState,
    ActivarEvaluableExtraction,
    ActualizarModalidadExtraction,
    ActualizarReglasExtraction,
    AgregarFechaExtraction,
    ConfigOperationExtraction,
    DesactivarEvaluableExtraction,
    ProposeConfigOperations,
)
from discord_bot.graph.tool_calling import structured_tool_call

_AUTHORIZED_ROLES = frozenset({ParticipantRole.TEACHER, ParticipantRole.ASSISTANT})

_ADMINISTRATIVE_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bparcial\b.{0,40}\b(es|ser[aá]|pasa|cambia)\b",
        r"\b(es|ser[aá]|pasa|cambia).{0,40}\bparcial\b",
        r"\bmodalidad\b.{0,40}\b(pasa|cambia|es|ser[aá])\b",
        r"\bfecha de (entrega|examen|parcial|final)\b",
        r"\bregla(s)? de (aprobaci[oó]n|cursada)\b",
        r"\bentrega\b.{0,40}\b(vence|cierra)\b",
    )
)


class A6KnowledgeCurator:
    """Extract typed config proposals and ingest teacher pedagogical material."""

    def __init__(
        self,
        *,
        config_store: ConfigStore,
        chat_model: BaseChatModel,
        kb_store: KbStore | None = None,
        vector_store: VectorStore | None = None,
        embedding_client: TextEmbeddingClient | None = None,
    ) -> None:
        self._config_store = config_store
        self._chat_model = chat_model
        self._kb_store = kb_store
        self._vector_store = vector_store
        self._embedding_client = embedding_client

    async def ingest_material(self, *, request: TeacherIngestRequest) -> TeacherIngestResult:
        rejection = authorize_teacher_ingest(role=request.role, surface=request.surface)
        if rejection is not None:
            return rejection
        content = request.text.strip()
        if not content:
            return TeacherIngestRejected(
                reason=TeacherIngestRejectionReason.UNSUPPORTED_COMMAND,
                body=EMPTY_MATERIAL_BODY,
            )
        if self._kb_store is None:
            return TeacherIngestUnavailable(body=KB_UNAVAILABLE_BODY)

        write = await self._kb_store.add_material(
            subject_id=request.subject_id,
            content_text=content,
            source_label=request.source_label,
            created_by=request.user_id,
        )
        if not isinstance(write, KbMaterialWritten):
            return TeacherIngestUnavailable(body=KB_UNAVAILABLE_BODY)

        vector_indexed = await self._index_material(write.material)
        suggested = _looks_administrative(content)
        return KbMaterialIngested(
            material=write.material,
            suggested_config_update=suggested,
            body=material_ingested_body(
                material=write.material,
                suggested=suggested,
                vector_indexed=vector_indexed,
            ),
            vector_indexed=vector_indexed,
        )

    async def _index_material(self, material: KbMaterial) -> bool | None:
        if self._vector_store is None or self._embedding_client is None:
            return None

        entries = await embed_material_chunks(
            (material,),
            embedding_client=self._embedding_client,
            logical_caller="a6.kb_chunk_embedding",
        )
        if not entries:
            return False

        indexed = await self._vector_store.upsert_chunks(
            subject_id=material.subject_id,
            entries=entries,
        )
        return isinstance(indexed, VectorUpserted) and indexed.chunk_count == len(entries)

    async def extract_config_update(
        self,
        *,
        request: TeacherIngestRequest,
        draft_id: ConfigUpdateDraftId,
        created_at: datetime,
    ) -> TeacherIngestResult:
        """Extract one typed proposal without choosing or persisting its identity."""
        rejection = authorize_teacher_ingest(role=request.role, surface=request.surface)
        if rejection is not None:
            return rejection

        extraction = await structured_tool_call(
            model=self._chat_model,
            schema=ProposeConfigOperations,
            messages=(
                SystemMessage(content=EXTRACTION_SYSTEM),
                HumanMessage(content=request.text),
            ),
        )
        if extraction is None:
            return TeacherIngestUnavailable(body=UNAVAILABLE_BODY)

        operations = _validated_operations(
            extractions=tuple(extraction.operations),
            source_text=request.text,
        )
        if not operations:
            return ConfigUpdateNoConfirmableFields(body=NO_FIELDS_BODY)

        published_snapshot: dict[ConfigStoreField, ConfigStoreFieldValue | None] = {}
        observed_versions: dict[ConfigStoreField, SourceVersion | None] = {}
        for field in ConfigStoreField:
            current = await self._config_store.get_field(
                subject_id=request.subject_id,
                field=field,
            )
            published = current.published()
            if published is None:
                published_snapshot[field] = None
                observed_versions[field] = None
            else:
                published_snapshot[field], observed_versions[field] = published

        built = apply_operations_to_published(
            operations=operations,
            published=published_snapshot,
            teacher_text=request.text,
        )
        if not built:
            return ConfigUpdateNoConfirmableFields(body=NO_FIELDS_BODY)

        proposals: list[ConfigUpdateFieldProposal] = []
        draft_fields: list[ConfigUpdateDraftField] = []
        for item in built:
            current_value = published_snapshot.get(item.field)
            proposals.append(
                ConfigUpdateFieldProposal(
                    field=item.field,
                    proposed_value=item.proposed_value,
                    source_fragment=item.source_fragment,
                    current_value=current_value,
                    conflicts_with_current=(
                        current_value is not None and current_value != item.proposed_value
                    ),
                )
            )
            draft_fields.append(
                ConfigUpdateDraftField(
                    field=item.field,
                    proposed_value=item.proposed_value,
                    source_fragment=item.source_fragment,
                    observed_source_version=observed_versions.get(item.field),
                )
            )

        draft = ConfigUpdateDraft(
            draft_id=draft_id,
            subject_id=request.subject_id,
            created_by=request.user_id,
            created_at=created_at,
            expires_at=created_at + DRAFT_TTL,
            fields=tuple(draft_fields),
        )
        proposal_tuple = tuple(proposals)
        missing_kb_labels = await self._missing_kb_labels_for_evaluables(
            subject_id=request.subject_id,
            proposals=proposal_tuple,
        )
        return ConfigUpdateDraftCreated(
            draft=draft,
            proposals=proposal_tuple,
            body=draft_created_body(
                draft=draft,
                proposals=proposal_tuple,
                missing_kb_labels=missing_kb_labels,
            ),
        )

    async def _missing_kb_labels_for_evaluables(
        self,
        *,
        subject_id: SubjectId,
        proposals: tuple[ConfigUpdateFieldProposal, ...],
    ) -> tuple[str, ...]:
        if self._kb_store is None:
            return ()
        evaluable_proposal = next(
            (
                proposal
                for proposal in proposals
                if proposal.field is ConfigStoreField.ACTIVE_EVALUABLES
            ),
            None,
        )
        if evaluable_proposal is None:
            return ()
        proposed = evaluable_proposal.proposed_value
        if not isinstance(proposed, tuple) or not proposed:
            return ()
        labels = tuple(item.label for item in proposed)
        materials = await self._kb_store.list_materials(subject_id=subject_id)
        return labels_missing_from_kb(materials=materials, labels=labels)


def authorize_teacher_ingest(
    *, role: ParticipantRole, surface: DiscordSurface
) -> TeacherIngestRejected | None:
    if role not in _AUTHORIZED_ROLES:
        return TeacherIngestRejected(
            reason=TeacherIngestRejectionReason.UNAUTHORIZED_ROLE,
            body=UNAUTHORIZED_BODY,
        )
    if surface is not DiscordSurface.TEACHER_MATERIAL:
        return TeacherIngestRejected(
            reason=TeacherIngestRejectionReason.WRONG_SURFACE,
            body=WRONG_SURFACE_BODY,
        )
    return None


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
        return {"terminal_reason": "expired", "outcome": draft_not_found()}
    if runtime.context.now - created.draft.created_at > DRAFT_TTL:
        return {"terminal_reason": "expired", "outcome": draft_not_found()}
    if request.subject_id != created.draft.subject_id:
        return {
            "outcome": draft_not_found(),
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


async def publish_confirmed_fields(
    state: A6ConfirmationState,
    runtime: Runtime[A6ConfirmationContext],
) -> dict[str, Any]:
    """Publish requested pending fields and freeze stale fields in draft state."""
    created = state.get("draft")
    if created is None:
        return {"terminal_reason": "completed", "outcome": draft_not_found()}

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
        pending_fields = remaining_pending_fields(updated.draft)
        summaries = tuple(
            published_field_summary(
                field=item.field,
                value=_checkpoint_field_value(by_field[item.field].proposed_value),
            )
            for item in published_tuple
            if item.field in by_field
        )
        outcome = ConfigUpdateConfirmed(
            published=published_tuple,
            stale=stale_tuple,
            not_confirmable=not_confirmable_tuple,
            body=confirmed_body(
                published=published_tuple,
                stale=stale_tuple,
                not_confirmable=not_confirmable_tuple,
                pending=pending_fields,
                published_summaries=summaries,
            ),
            pending=pending_fields,
        )
    return {
        "draft": updated,
        "outcome": outcome,
        "terminal_reason": "completed" if not pending and not writer_unavailable else None,
    }


def _validated_operations(
    *,
    extractions: tuple[ConfigOperationExtraction, ...],
    source_text: str,
) -> tuple[ConfigOperation, ...]:
    operations: list[ConfigOperation] = []
    for item in extractions:
        resolved = resolve_source_fragment(
            fragment=item.source_fragment,
            source_text=source_text,
        )
        if resolved is None:
            continue
        operations.append(_to_domain_operation(item, source_fragment=resolved))
    return tuple(operations)


def _to_domain_operation(
    item: ConfigOperationExtraction,
    *,
    source_fragment: str,
) -> ConfigOperation:
    if isinstance(item, ActivarEvaluableExtraction):
        return ActivarEvaluableOp(
            label=item.label,
            assistance_mode_floor=item.assistance_mode_floor,
            source_fragment=source_fragment,
        )
    if isinstance(item, DesactivarEvaluableExtraction):
        return DesactivarEvaluableOp(
            label=item.label,
            source_fragment=source_fragment,
        )
    if isinstance(item, AgregarFechaExtraction):
        return AgregarFechaOp(
            line=item.line,
            replace_all=item.replace_all,
            source_fragment=source_fragment,
        )
    if isinstance(item, ActualizarReglasExtraction):
        return ActualizarReglasOp(
            text=item.text,
            replace_all=item.replace_all,
            source_fragment=source_fragment,
        )
    if isinstance(item, ActualizarModalidadExtraction):
        return ActualizarModalidadOp(
            text=item.text,
            source_fragment=source_fragment,
        )
    raise AssertionError(f"unhandled extraction: {item!r}")


def _looks_administrative(content: str) -> bool:
    return any(pattern.search(content) for pattern in _ADMINISTRATIVE_PATTERNS)


def _checkpoint_field_value(value: object) -> ConfigStoreFieldValue:
    """Restore tuple field values that msgpack may have decoded as lists."""
    if isinstance(value, list):
        return tuple(cast(list[ActiveEvaluable], value))
    return cast(ConfigStoreFieldValue, value)
