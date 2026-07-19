"""Behavior tests for the A6 /incorporar-material content path."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.config_update import (
    KbMaterialIngested,
    TeacherCommand,
    TeacherIngestRejected,
    TeacherIngestRejectionReason,
    TeacherIngestRequest,
    TeacherIngestUnavailable,
)
from discord_bot.domain.kb import VectorSearchCompleted
from discord_bot.domain.models import (
    DiscordSurface,
    ParticipantRole,
    SubjectId,
    UserId,
)
from discord_bot.graph.agents.a6_curator import A6KnowledgeCurator
from discord_bot.graph.pipeline.a6_confirmation import A6ConfirmationRunner
from discord_bot.graph.pipeline.teacher_ingest import teacher_ingest
from tests.fakes.chat_model import FakeToolCallingChatModel
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.config_store_writer import FakeConfigStoreWriter
from tests.fakes.embedding_client import FakeTextEmbeddingClient
from tests.fakes.kb_store import FakeKbStore
from tests.fakes.vector_store import FakeVectorStore

SUBJECT = SubjectId("algebra")
TEACHER = UserId("teacher-1")


def build_curator(
    *,
    kb_store: FakeKbStore | None = None,
    vector_store: FakeVectorStore | None = None,
    embedding_client: FakeTextEmbeddingClient | None = None,
) -> tuple[A6KnowledgeCurator, FakeKbStore, A6ConfirmationRunner]:
    config_store = FakeConfigStore()
    writer = FakeConfigStoreWriter(config_store=config_store)
    kb = kb_store or FakeKbStore()
    curator = A6KnowledgeCurator(
        config_store=config_store,
        chat_model=FakeToolCallingChatModel([RuntimeError("model unavailable")]),
        kb_store=kb,
        vector_store=vector_store,
        embedding_client=embedding_client,
    )
    runner = A6ConfirmationRunner(
        saver=InMemorySaver(),
        store=InMemoryStore(),
        curator=curator,
        config_store=config_store,
        config_store_writer=writer,
    )
    return curator, kb, runner


def material_request(
    *,
    role: ParticipantRole = ParticipantRole.TEACHER,
    surface: DiscordSurface = DiscordSurface.TEACHER_MATERIAL,
    text: str = "Apunte de límites: definición epsilon-delta con ejemplos.",
    source_label: str | None = "apunte-limites.md",
) -> TeacherIngestRequest:
    return TeacherIngestRequest(
        subject_id=SUBJECT,
        user_id=TEACHER,
        role=role,
        surface=surface,
        command=TeacherCommand.INCORPORAR_MATERIAL,
        text=text,
        source_label=source_label,
    )


@pytest.mark.asyncio
async def test_teacher_material_is_versioned_into_kb_store() -> None:
    curator, kb, runner = build_curator()

    result = await teacher_ingest(request=material_request(), a6=curator, a6_confirmation=runner)

    assert isinstance(result, KbMaterialIngested)
    assert len(kb.materials) == 1
    stored = kb.materials[0]
    assert stored.subject_id == SUBJECT
    assert stored.content_text == ("Apunte de límites: definición epsilon-delta con ejemplos.")
    assert stored.source_label == "apunte-limites.md"
    assert stored.created_by == TEACHER
    assert result.material == stored
    assert result.suggested_config_update is False
    assert str(stored.source_version) in result.body


@pytest.mark.asyncio
async def test_teacher_material_is_chunked_and_indexed_when_vector_store_is_configured() -> None:
    vector_store = FakeVectorStore()
    embedding_client = FakeTextEmbeddingClient()
    curator, kb, runner = build_curator(
        vector_store=vector_store,
        embedding_client=embedding_client,
    )

    result = await teacher_ingest(
        request=material_request(text="Apunte de límites: continuidad y límite."),
        a6=curator,
        a6_confirmation=runner,
    )
    search = await vector_store.search(subject_id=SUBJECT, embedding=(2.0, 0.0, 38.0), limit=5)

    assert isinstance(result, KbMaterialIngested)
    assert result.vector_indexed is True
    assert len(kb.materials) == 1
    assert embedding_client.requests == [
        (("Apunte de límites: continuidad y límite.",), "a6.kb_chunk_embedding")
    ]
    assert isinstance(search, VectorSearchCompleted)
    assert len(search.hits) == 1
    hit = search.hits[0]
    assert hit.subject_id == SUBJECT
    assert hit.material_id == result.material.material_id
    assert hit.source_version == result.material.source_version


@pytest.mark.asyncio
async def test_vector_store_unavailable_keeps_kb_material_and_reports_unindexed() -> None:
    curator, kb, runner = build_curator(
        vector_store=FakeVectorStore(unavailable=True),
        embedding_client=FakeTextEmbeddingClient(),
    )

    result = await teacher_ingest(request=material_request(), a6=curator, a6_confirmation=runner)

    assert isinstance(result, KbMaterialIngested)
    assert len(kb.materials) == 1
    assert result.vector_indexed is False
    assert "índice semántico" in result.body


@pytest.mark.asyncio
async def test_unauthorized_role_is_rejected_before_kb_write() -> None:
    curator, kb, runner = build_curator()

    result = await teacher_ingest(
        request=material_request(role=ParticipantRole.STUDENT),
        a6=curator,
        a6_confirmation=runner,
    )

    assert isinstance(result, TeacherIngestRejected)
    assert result.reason is TeacherIngestRejectionReason.UNAUTHORIZED_ROLE
    assert kb.materials == []


@pytest.mark.asyncio
async def test_wrong_surface_is_rejected_before_kb_write() -> None:
    curator, kb, runner = build_curator()

    result = await teacher_ingest(
        request=material_request(surface=DiscordSurface.STUDENT_PUBLIC),
        a6=curator,
        a6_confirmation=runner,
    )

    assert isinstance(result, TeacherIngestRejected)
    assert result.reason is TeacherIngestRejectionReason.WRONG_SURFACE
    assert kb.materials == []


@pytest.mark.asyncio
async def test_administrative_looking_content_suggests_config_command_without_writes() -> None:
    curator, kb, runner = build_curator()

    result = await teacher_ingest(
        request=material_request(
            text="El parcial es el 20/08 y la modalidad pasa a virtual.",
        ),
        a6=curator,
        a6_confirmation=runner,
    )

    assert isinstance(result, KbMaterialIngested)
    assert result.suggested_config_update is True
    assert "/actualizar-catedra" in result.body
    assert len(kb.materials) == 1


@pytest.mark.asyncio
async def test_date_mentions_in_default_content_are_still_ingested() -> None:
    curator, kb, runner = build_curator()

    result = await teacher_ingest(
        request=material_request(
            text="Guía de ejercicios sobre series, incluye el tema visto el 12/06.",
        ),
        a6=curator,
        a6_confirmation=runner,
    )

    assert isinstance(result, KbMaterialIngested)
    assert len(kb.materials) == 1


@pytest.mark.asyncio
async def test_empty_material_text_is_rejected_without_write() -> None:
    curator, kb, runner = build_curator()

    result = await teacher_ingest(
        request=material_request(text="   ", source_label=None),
        a6=curator,
        a6_confirmation=runner,
    )

    assert isinstance(result, TeacherIngestRejected)
    assert kb.materials == []


@pytest.mark.asyncio
async def test_kb_store_outage_fails_closed() -> None:
    curator, kb, runner = build_curator(kb_store=FakeKbStore(unavailable=True))

    result = await teacher_ingest(request=material_request(), a6=curator, a6_confirmation=runner)

    assert isinstance(result, TeacherIngestUnavailable)
    assert kb.materials == []


@pytest.mark.asyncio
async def test_curator_without_kb_store_reports_unavailable() -> None:
    config_store = FakeConfigStore()
    curator = A6KnowledgeCurator(
        config_store=config_store,
        chat_model=FakeToolCallingChatModel([RuntimeError("model unavailable")]),
    )
    runner = A6ConfirmationRunner(
        saver=InMemorySaver(),
        store=InMemoryStore(),
        curator=curator,
        config_store=config_store,
        config_store_writer=FakeConfigStoreWriter(config_store=config_store),
    )

    result = await teacher_ingest(request=material_request(), a6=curator, a6_confirmation=runner)

    assert isinstance(result, TeacherIngestUnavailable)
