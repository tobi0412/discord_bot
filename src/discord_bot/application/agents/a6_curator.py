"""A6 knowledge curator agent — teacher config update and content ingestion paths."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from discord_bot.application.kb_chunking import chunk_kb_material
from discord_bot.domain.models import (
    ActiveEvaluable,
    AssistanceMode,
    ConfigStoreField,
    ConfigStoreFieldAvailable,
    ConfigStoreFieldValue,
    ConfigUpdateConfirmationRequest,
    ConfigUpdateConfirmed,
    ConfigUpdateDraft,
    ConfigUpdateDraftCreated,
    ConfigUpdateDraftField,
    ConfigUpdateDraftId,
    ConfigUpdateDraftNotFound,
    ConfigUpdateFieldProposal,
    ConfigUpdateNoConfirmableFields,
    ConfigUpdatePublishedField,
    DiscordSurface,
    KbMaterial,
    KbMaterialIngested,
    ParticipantRole,
    SourceVersion,
    TeacherIngestRejected,
    TeacherIngestRejectionReason,
    TeacherIngestRequest,
    TeacherIngestResult,
    TeacherIngestUnavailable,
    VectorIndexEntry,
    VectorUpserted,
)
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.config_store_writer import (
    ConfigStoreFieldPublished,
    ConfigStoreWriter,
)
from discord_bot.domain.ports.config_update_draft_store import ConfigUpdateDraftStore
from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingClient,
    TextEmbeddingsCreated,
)
from discord_bot.domain.ports.kb_store import KbMaterialWritten, KbStore
from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionUnavailable,
)
from discord_bot.domain.ports.vector_store import VectorStore

DRAFT_TTL = timedelta(hours=24)

_AUTHORIZED_ROLES = frozenset({ParticipantRole.TEACHER, ParticipantRole.ASSISTANT})

_EXTRACTION_SYSTEM = (
    "Extract official course configuration updates from the teacher text. "
    'Reply with JSON only: {"fields": [{"field": ..., "value": ..., '
    '"source_fragment": ...}]}. '
    "field is one of dates, rules, modality, active_evaluables. "
    "For dates, rules, and modality, value is normalized Spanish text. "
    "For active_evaluables, value is the complete list of "
    '{"label": ..., "assistance_mode_floor": "normal|guided_only|refuse_solution"}. '
    "source_fragment must be an exact verbatim substring of the input that supports "
    "the value. Only include fields explicitly present in the text."
)


def _default_draft_id() -> ConfigUpdateDraftId:
    return ConfigUpdateDraftId(uuid.uuid4().hex[:12])


class A6KnowledgeCurator:
    """Curate teacher configuration updates into drafts and confirmed publications."""

    def __init__(
        self,
        *,
        config_store: ConfigStore,
        config_store_writer: ConfigStoreWriter,
        draft_store: ConfigUpdateDraftStore,
        llm_client: LLMClient,
        kb_store: KbStore | None = None,
        vector_store: VectorStore | None = None,
        embedding_client: TextEmbeddingClient | None = None,
        now: Callable[[], datetime] | None = None,
        draft_id_factory: Callable[[], ConfigUpdateDraftId] | None = None,
    ) -> None:
        self._config_store = config_store
        self._config_store_writer = config_store_writer
        self._draft_store = draft_store
        self._llm_client = llm_client
        self._kb_store = kb_store
        self._vector_store = vector_store
        self._embedding_client = embedding_client
        self._now = now or (lambda: datetime.now(UTC))
        self._draft_id_factory = draft_id_factory or _default_draft_id

    async def ingest_material(self, *, request: TeacherIngestRequest) -> TeacherIngestResult:
        rejection = _authorize(role=request.role, surface=request.surface)
        if rejection is not None:
            return rejection
        content = request.text.strip()
        if not content:
            return TeacherIngestRejected(
                reason=TeacherIngestRejectionReason.UNSUPPORTED_COMMAND,
                body=(
                    "No recibí contenido para incorporar. Enviá el material "
                    "pedagógico junto con el comando."
                ),
            )
        if self._kb_store is None:
            return TeacherIngestUnavailable(body=_KB_UNAVAILABLE_BODY)

        write = await self._kb_store.add_material(
            subject_id=request.subject_id,
            content_text=content,
            source_label=request.source_label,
            created_by=request.user_id,
        )
        if not isinstance(write, KbMaterialWritten):
            return TeacherIngestUnavailable(body=_KB_UNAVAILABLE_BODY)

        vector_indexed = await self._index_material(write.material)
        suggested = _looks_administrative(content)
        return KbMaterialIngested(
            material=write.material,
            suggested_config_update=suggested,
            body=_material_ingested_body(
                material=write.material,
                suggested=suggested,
                vector_indexed=vector_indexed,
            ),
            vector_indexed=vector_indexed,
        )

    async def _index_material(self, material: KbMaterial) -> bool | None:
        if self._vector_store is None or self._embedding_client is None:
            return None

        chunks = chunk_kb_material(material)
        if not chunks:
            return False

        embeddings = await self._embedding_client.embed_texts(
            texts=tuple(chunk.content_text for chunk in chunks),
            logical_caller="a6.kb_chunk_embedding",
        )
        if not isinstance(embeddings, TextEmbeddingsCreated):
            return False
        if len(embeddings.embeddings) != len(chunks):
            return False

        entries = tuple(
            VectorIndexEntry(
                chunk_id=chunk.chunk_id,
                subject_id=chunk.subject_id,
                material_id=chunk.material_id,
                source_version=chunk.source_version,
                embedding=embedding,
            )
            for chunk, embedding in zip(chunks, embeddings.embeddings, strict=True)
        )
        indexed = await self._vector_store.upsert_chunks(
            subject_id=material.subject_id,
            entries=entries,
        )
        return isinstance(indexed, VectorUpserted) and indexed.chunk_count == len(entries)

    async def propose_config_update(self, *, request: TeacherIngestRequest) -> TeacherIngestResult:
        rejection = _authorize(role=request.role, surface=request.surface)
        if rejection is not None:
            return rejection

        completion = await self._llm_client.complete(
            LlmCompletionRequest(
                prompt=request.text,
                system=_EXTRACTION_SYSTEM,
                logical_caller="a6.config_update_extraction",
            )
        )
        if isinstance(completion, LlmCompletionUnavailable):
            return TeacherIngestUnavailable(body=_UNAVAILABLE_BODY)

        candidates = _parse_extraction(content=completion.content, text=request.text)
        if not candidates:
            return ConfigUpdateNoConfirmableFields(body=_NO_FIELDS_BODY)

        proposals: list[ConfigUpdateFieldProposal] = []
        draft_fields: list[ConfigUpdateDraftField] = []
        for field, value, fragment in candidates:
            current = await self._config_store.get_field(subject_id=request.subject_id, field=field)
            current_value: ConfigStoreFieldValue | None = None
            observed_version: SourceVersion | None = None
            if isinstance(current, ConfigStoreFieldAvailable):
                current_value = current.value
                observed_version = current.source_version
            proposals.append(
                ConfigUpdateFieldProposal(
                    field=field,
                    proposed_value=value,
                    source_fragment=fragment,
                    current_value=current_value,
                    conflicts_with_current=(current_value is not None and current_value != value),
                )
            )
            draft_fields.append(
                ConfigUpdateDraftField(
                    field=field,
                    proposed_value=value,
                    source_fragment=fragment,
                    observed_source_version=observed_version,
                )
            )

        now = self._now()
        draft = ConfigUpdateDraft(
            draft_id=self._draft_id_factory(),
            subject_id=request.subject_id,
            created_by=request.user_id,
            created_at=now,
            expires_at=now + DRAFT_TTL,
            fields=tuple(draft_fields),
        )
        await self._draft_store.create(draft=draft)
        return ConfigUpdateDraftCreated(
            draft=draft,
            proposals=tuple(proposals),
            body=_draft_created_body(draft=draft, proposals=tuple(proposals)),
        )

    async def confirm_config_update(
        self, *, request: ConfigUpdateConfirmationRequest
    ) -> TeacherIngestResult:
        rejection = _authorize(role=request.role, surface=request.surface)
        if rejection is not None:
            return rejection

        draft = await self._draft_store.get_active(
            subject_id=request.subject_id,
            draft_id=request.draft_id,
            now=self._now(),
        )
        if draft is None:
            return ConfigUpdateDraftNotFound(body=_DRAFT_NOT_FOUND_BODY)

        published: list[ConfigUpdatePublishedField] = []
        stale: list[ConfigStoreField] = []
        not_confirmable: list[ConfigStoreField] = []
        for field in request.fields:
            draft_field = draft.field_for(field)
            if draft_field is None or draft_field.confirmed:
                not_confirmable.append(field)
                continue

            current = await self._config_store.get_field(subject_id=request.subject_id, field=field)
            current_version: SourceVersion | None = None
            if isinstance(current, ConfigStoreFieldAvailable):
                current_version = current.source_version
            if current_version != draft_field.observed_source_version:
                stale.append(field)
                continue

            write = await self._config_store_writer.publish_field(
                subject_id=request.subject_id,
                field=field,
                value=draft_field.proposed_value,
            )
            if not isinstance(write, ConfigStoreFieldPublished):
                if published:
                    await self._draft_store.mark_fields_confirmed(
                        subject_id=request.subject_id,
                        draft_id=request.draft_id,
                        fields=tuple(item.field for item in published),
                    )
                return TeacherIngestUnavailable(
                    body=_writer_unavailable_body(published=tuple(published))
                )
            published.append(
                ConfigUpdatePublishedField(field=field, source_version=write.source_version)
            )

        if published:
            await self._draft_store.mark_fields_confirmed(
                subject_id=request.subject_id,
                draft_id=request.draft_id,
                fields=tuple(item.field for item in published),
            )
        return ConfigUpdateConfirmed(
            published=tuple(published),
            stale=tuple(stale),
            not_confirmable=tuple(not_confirmable),
            body=_confirmed_body(
                published=tuple(published),
                stale=tuple(stale),
                not_confirmable=tuple(not_confirmable),
            ),
        )


def _authorize(*, role: ParticipantRole, surface: DiscordSurface) -> TeacherIngestRejected | None:
    if role not in _AUTHORIZED_ROLES:
        return TeacherIngestRejected(
            reason=TeacherIngestRejectionReason.UNAUTHORIZED_ROLE,
            body=(
                "Solo docentes o ayudantes autorizados pueden actualizar "
                "la configuración de la cátedra."
            ),
        )
    if surface is not DiscordSurface.TEACHER_MATERIAL:
        return TeacherIngestRejected(
            reason=TeacherIngestRejectionReason.WRONG_SURFACE,
            body=("Este comando solo funciona en el canal de material registrado para la cátedra."),
        )
    return None


_ExtractionCandidate = tuple[ConfigStoreField, ConfigStoreFieldValue, str]


def _parse_extraction(*, content: str, text: str) -> tuple[_ExtractionCandidate, ...]:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        return ()
    raw_fields = payload.get("fields") if isinstance(payload, dict) else None
    if not isinstance(raw_fields, list):
        return ()

    candidates: list[_ExtractionCandidate] = []
    seen: set[ConfigStoreField] = set()
    for item in raw_fields:
        candidate = _parse_extraction_item(item=item, text=text)
        if candidate is None or candidate[0] in seen:
            continue
        seen.add(candidate[0])
        candidates.append(candidate)
    return tuple(candidates)


def _parse_extraction_item(*, item: object, text: str) -> _ExtractionCandidate | None:
    if not isinstance(item, dict):
        return None
    raw_field = item.get("field")
    fragment = item.get("source_fragment")
    if not isinstance(raw_field, str) or not isinstance(fragment, str):
        return None
    if not fragment or fragment not in text:
        return None
    try:
        field = ConfigStoreField(raw_field)
    except ValueError:
        return None
    value = _parse_field_value(field=field, raw_value=item.get("value"))
    if value is None:
        return None
    return (field, value, fragment)


def _parse_field_value(
    *, field: ConfigStoreField, raw_value: object
) -> ConfigStoreFieldValue | None:
    if field is ConfigStoreField.ACTIVE_EVALUABLES:
        if not isinstance(raw_value, list):
            return None
        evaluables: list[ActiveEvaluable] = []
        for entry in raw_value:
            if not isinstance(entry, dict):
                return None
            label = entry.get("label")
            raw_floor = entry.get("assistance_mode_floor")
            if not isinstance(label, str) or not label or not isinstance(raw_floor, str):
                return None
            try:
                floor = AssistanceMode(raw_floor)
            except ValueError:
                return None
            evaluables.append(ActiveEvaluable(label=label, assistance_mode_floor=floor))
        return tuple(evaluables)
    if not isinstance(raw_value, str) or not raw_value:
        return None
    return raw_value


_UNAVAILABLE_BODY = (
    "No pude procesar la actualización en este momento. "
    "No se guardó ningún cambio; volvé a intentarlo más tarde."
)

_NO_FIELDS_BODY = (
    "No encontré campos de configuración confirmables en el texto "
    "(fechas, reglas, modalidad o evaluables activos con cita clara). "
    "No se guardó ningún borrador."
)

_DRAFT_NOT_FOUND_BODY = (
    "No hay un borrador pendiente con ese identificador para esta materia "
    "(puede haber expirado a las 24 horas). Volvé a enviar /actualizar-catedra."
)

_KB_UNAVAILABLE_BODY = (
    "No pude incorporar el material en este momento. "
    "No se guardó nada; volvé a intentarlo más tarde."
)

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


def _looks_administrative(content: str) -> bool:
    return any(pattern.search(content) for pattern in _ADMINISTRATIVE_PATTERNS)


def _material_ingested_body(
    *,
    material: KbMaterial,
    suggested: bool,
    vector_indexed: bool | None = None,
) -> str:
    lines = [
        "Material incorporado a la base de conocimiento de la materia "
        f"(versión {material.source_version})."
    ]
    if material.source_label:
        lines.append(f"Fuente: {material.source_label}.")
    if vector_indexed is True:
        lines.append("Índice semántico actualizado.")
    elif vector_indexed is False:
        lines.append(
            "El material quedó guardado en KB Store, pero no pude actualizar el índice semántico."
        )
    if suggested:
        lines.append(
            "El contenido parece incluir información administrativa (fechas, reglas "
            "o modalidad). Si querés publicarla como información oficial, enviala "
            "también con /actualizar-catedra; este comando solo guarda material "
            "pedagógico."
        )
    return "\n".join(lines)


def _format_value(value: ConfigStoreFieldValue) -> str:
    if isinstance(value, tuple):
        if not value:
            return "sin evaluables activos"
        return ", ".join(
            f"{item.label} (mínimo {item.assistance_mode_floor.value})" for item in value
        )
    return value


def _draft_created_body(
    *,
    draft: ConfigUpdateDraft,
    proposals: tuple[ConfigUpdateFieldProposal, ...],
) -> str:
    lines = [f"Borrador de configuración {draft.draft_id} creado. Campos propuestos:"]
    for proposal in proposals:
        lines.append(
            f"- {proposal.field.value}: {_format_value(proposal.proposed_value)}"
            f' (fuente: "{proposal.source_fragment}")'
        )
        if proposal.conflicts_with_current and proposal.current_value is not None:
            lines.append(
                f"  ⚠ difiere del valor publicado actual: {_format_value(proposal.current_value)}"
            )
    lines.append(
        "Ningún campo fue publicado. Confirmá campo por campo con el borrador "
        f"{draft.draft_id}; expira en 24 horas."
    )
    return "\n".join(lines)


def _confirmed_body(
    *,
    published: tuple[ConfigUpdatePublishedField, ...],
    stale: tuple[ConfigStoreField, ...],
    not_confirmable: tuple[ConfigStoreField, ...],
) -> str:
    lines: list[str] = []
    if published:
        names = ", ".join(item.field.value for item in published)
        lines.append(f"Campos publicados en la configuración oficial: {names}.")
    if stale:
        names = ", ".join(field.value for field in stale)
        lines.append(
            f"Campos no publicados por cambios posteriores al borrador: {names}. "
            "Revisá el valor vigente y generá un borrador nuevo."
        )
    if not_confirmable:
        names = ", ".join(field.value for field in not_confirmable)
        lines.append(
            f"Campos no confirmables (no están en el borrador o ya fueron confirmados): {names}."
        )
    if not lines:
        lines.append("No se publicó ningún campo.")
    return "\n".join(lines)


def _writer_unavailable_body(*, published: tuple[ConfigUpdatePublishedField, ...]) -> str:
    if not published:
        return (
            "No pude publicar la configuración en este momento. "
            "No se aplicó ningún cambio; volvé a intentarlo."
        )
    names = ", ".join(item.field.value for item in published)
    return (
        f"Se publicaron los campos {names}, pero la publicación se interrumpió. "
        "Reintentá la confirmación para los campos restantes."
    )
