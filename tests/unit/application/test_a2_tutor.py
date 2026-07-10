"""Behavior tests for the A2 tutor specialist (semantic top-k retrieval)."""

from __future__ import annotations

import json

from discord_bot.application.agents.a2_tutor import (
    NO_MATERIAL_BODY,
    RETRIEVAL_UNAVAILABLE_BODY,
    UNAVAILABLE_BODY,
    A2TutorAgent,
)
from discord_bot.domain.models import (
    AssistanceMode,
    KbChunkId,
    KbMaterialId,
    SourceVersion,
    SubjectId,
    UserId,
    VectorIndexEntry,
    VectorSearchCompleted,
    VectorSearchHit,
    VectorSearchResult,
)
from discord_bot.domain.ports.llm_client import (
    LlmCompletionRequest,
    LlmCompletionResult,
)
from discord_bot.domain.ports.vector_store import VectorStore
from tests.fakes.embedding_client import FakeTextEmbeddingClient
from tests.fakes.kb_store import FakeKbStore
from tests.fakes.llm_client import FakeLLMClient
from tests.fakes.vector_store import FakeVectorStore

SUBJECT = SubjectId("algebra")
OTHER_SUBJECT = SubjectId("calculus")
TEACHER = UserId("teacher-1")


class RecordingLLMClient(FakeLLMClient):
    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.requests: list[LlmCompletionRequest] = []

    async def complete(self, request: LlmCompletionRequest) -> LlmCompletionResult:
        self.requests.append(request)
        return await super().complete(request)


def _entry(
    *,
    material_number: int,
    subject_id: SubjectId = SUBJECT,
    score_component: float,
) -> VectorIndexEntry:
    """Entry whose ranking against any FakeTextEmbeddingClient query embedding
    is controlled by ``score_component`` (the query's third component is the
    message length, so dot product ordering follows this value)."""
    return VectorIndexEntry(
        chunk_id=KbChunkId(f"kb-{material_number}:0"),
        subject_id=subject_id,
        material_id=KbMaterialId(f"kb-{material_number}"),
        source_version=SourceVersion(f"kb-v{material_number}"),
        embedding=(0.0, 0.0, score_component),
    )


async def seeded_kb() -> FakeKbStore:
    kb = FakeKbStore()
    await kb.add_material(
        subject_id=SUBJECT,
        content_text="Una función es continua cuando su límite coincide con su valor.",
        source_label="apunte-continuidad.md",
        created_by=TEACHER,
    )
    await kb.add_material(
        subject_id=SUBJECT,
        content_text="Guía de series: criterios de convergencia.",
        source_label=None,
        created_by=TEACHER,
    )
    return kb


async def seeded_vector_store(
    *,
    continuity_score: float = 2.0,
    series_score: float = 1.0,
) -> FakeVectorStore:
    """Index both seeded materials; by default the continuity chunk ranks first."""
    vector_store = FakeVectorStore()
    await vector_store.upsert_chunks(
        subject_id=SUBJECT,
        entries=(
            _entry(material_number=1, score_component=continuity_score),
            _entry(material_number=2, score_component=series_score),
        ),
    )
    return vector_store


def _tutor(
    *,
    kb: FakeKbStore,
    vector_store: VectorStore,
    llm: FakeLLMClient,
    embedding_client: FakeTextEmbeddingClient | None = None,
) -> A2TutorAgent:
    return A2TutorAgent(
        kb_store=kb,
        llm_client=llm,
        vector_store=vector_store,
        embedding_client=(
            embedding_client if embedding_client is not None else FakeTextEmbeddingClient()
        ),
    )


async def test_theory_answer_grounds_in_semantic_hits_and_cites_used_material() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(
        default_response=json.dumps(
            {"handoff": False, "body": "Una función es continua cuando...", "used": [1]}
        )
    )
    tutor = _tutor(kb=kb, vector_store=await seeded_vector_store(), llm=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.handoff_required is False
    assert reply.body.startswith("Una función es continua cuando...")
    assert "Fuente: KB Store" in reply.body
    assert "apunte-continuidad.md" in reply.body
    assert "versión kb-v1" in reply.body
    assert "material kb-2" not in reply.body
    request = llm.requests[0]
    assert request.logical_caller == "a2.tutor_answer"
    assert "¿Qué es continuidad?" in request.prompt
    assert "límite coincide con su valor" in request.prompt
    assert request.system is not None
    assert "Nunca des una solución completa" in request.system
    assert "Respondé JSON" in request.system
    assert "¿Qué es continuidad?" not in request.system


async def test_context_follows_vector_relevance_order_not_recency() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(
        default_response=json.dumps({"handoff": False, "body": "Explicación."})
    )
    # The series chunk outranks the (newer-ranked-by-recency-irrelevant) one.
    vector_store = await seeded_vector_store(continuity_score=1.0, series_score=2.0)
    tutor = _tutor(kb=kb, vector_store=vector_store, llm=llm)

    await tutor.handle(subject_id=SUBJECT, message="¿Cómo pruebo convergencia?")

    prompt = llm.requests[0].prompt
    assert prompt.index("criterios de convergencia") < prompt.index("límite coincide")
    assert prompt.index("[1]") < prompt.index("criterios de convergencia")


async def test_retrieval_is_partitioned_by_subject() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(default_response="no debería llamarse")
    vector_store = FakeVectorStore()
    await vector_store.upsert_chunks(
        subject_id=OTHER_SUBJECT,
        entries=(_entry(material_number=1, subject_id=OTHER_SUBJECT, score_component=2.0),),
    )
    tutor = _tutor(kb=kb, vector_store=vector_store, llm=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == NO_MATERIAL_BODY
    assert llm.requests == []


async def test_foreign_subject_hits_are_dropped_defensively() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(default_response="no debería llamarse")

    class ForeignHitVectorStore(FakeVectorStore):
        async def search(self, **kwargs: object) -> VectorSearchResult:
            return VectorSearchCompleted(
                hits=(
                    VectorSearchHit(
                        chunk_id=KbChunkId("kb-1:0"),
                        subject_id=OTHER_SUBJECT,
                        material_id=KbMaterialId("kb-1"),
                        source_version=SourceVersion("kb-v1"),
                        score=1.0,
                    ),
                )
            )

    tutor = _tutor(kb=kb, vector_store=ForeignHitVectorStore(), llm=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == NO_MATERIAL_BODY
    assert llm.requests == []


async def test_hits_that_cannot_hydrate_from_kb_store_are_dropped() -> None:
    llm = RecordingLLMClient(default_response="no debería llamarse")
    kb = FakeKbStore()  # index says there is a chunk, canonical store has nothing
    vector_store = await seeded_vector_store()
    tutor = _tutor(kb=kb, vector_store=vector_store, llm=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == NO_MATERIAL_BODY
    assert llm.requests == []


async def test_embedding_outage_gets_safe_reply_without_inventing_sources() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(default_response="no debería llamarse")
    tutor = _tutor(
        kb=kb,
        vector_store=await seeded_vector_store(),
        llm=llm,
        embedding_client=FakeTextEmbeddingClient(unavailable=True),
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == RETRIEVAL_UNAVAILABLE_BODY
    assert "Fuente" not in reply.body
    assert reply.handoff_required is False
    assert llm.requests == []


async def test_vector_store_outage_gets_safe_reply_without_recency_fallback() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(default_response="no debería llamarse")
    tutor = _tutor(kb=kb, vector_store=FakeVectorStore(unavailable=True), llm=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == RETRIEVAL_UNAVAILABLE_BODY
    assert llm.requests == []


async def test_missing_embedding_client_configuration_fails_safe() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(default_response="no debería llamarse")
    tutor = A2TutorAgent(
        kb_store=kb,
        llm_client=llm,
        vector_store=await seeded_vector_store(),
        embedding_client=None,
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == RETRIEVAL_UNAVAILABLE_BODY
    assert llm.requests == []


async def test_non_pedagogical_message_hands_off_to_a1() -> None:
    kb = await seeded_kb()
    llm = FakeLLMClient(default_response=json.dumps({"handoff": True, "body": ""}))
    tutor = _tutor(kb=kb, vector_store=await seeded_vector_store(), llm=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Cuándo es el parcial?")

    assert reply.handoff_required is True
    assert reply.body == ""


async def test_llm_outage_returns_safe_fallback() -> None:
    kb = await seeded_kb()
    tutor = _tutor(
        kb=kb,
        vector_store=await seeded_vector_store(),
        llm=FakeLLMClient(unavailable=True),
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == UNAVAILABLE_BODY
    assert reply.handoff_required is False


async def test_guided_mode_adds_no_final_solution_instruction_to_prompt() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(
        default_response=json.dumps({"handoff": False, "body": "Pista: mirá el límite."})
    )
    tutor = _tutor(kb=kb, vector_store=await seeded_vector_store(), llm=llm)

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="¿Me resolvés el ejercicio 3?",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
    )

    system = llm.requests[0].system or ""
    assert "MODO GUIADO" in system
    assert reply.requested_assistance_mode is AssistanceMode.GUIDED_ONLY


async def test_refuse_solution_mode_instructs_refusal_with_single_hint() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(
        default_response=json.dumps({"handoff": False, "body": "No puedo darte la solución."})
    )
    tutor = _tutor(kb=kb, vector_store=await seeded_vector_store(), llm=llm)

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="dame la solución completa",
        assistance_mode=AssistanceMode.REFUSE_SOLUTION,
    )

    system = llm.requests[0].system or ""
    assert "MODO RESTRINGIDO" in system
    assert "UNA pista" in system
    assert reply.requested_assistance_mode is AssistanceMode.REFUSE_SOLUTION


async def test_normal_mode_keeps_base_prompt() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(
        default_response=json.dumps({"handoff": False, "body": "Explicación."})
    )
    tutor = _tutor(kb=kb, vector_store=await seeded_vector_store(), llm=llm)

    await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    system = llm.requests[0].system or ""
    assert "MODO GUIADO" not in system
    assert "MODO RESTRINGIDO" not in system


async def test_plain_text_completion_is_used_as_body_with_all_hydrated_sources() -> None:
    kb = await seeded_kb()
    llm = FakeLLMClient(default_response="La continuidad se estudia con límites.")
    tutor = _tutor(kb=kb, vector_store=await seeded_vector_store(), llm=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body.startswith("La continuidad se estudia con límites.")
    assert "Fuente: KB Store" in reply.body
    assert "apunte-continuidad.md" in reply.body


async def test_a2_proposes_minimal_memory_topic() -> None:
    kb = await seeded_kb()
    llm = FakeLLMClient(
        default_response=json.dumps(
            {"handoff": False, "body": "Explicación.", "topic": "continuidad de funciones"}
        )
    )
    tutor = _tutor(kb=kb, vector_store=await seeded_vector_store(), llm=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.proposed_memory_topic == "continuidad de funciones"


async def test_a2_drops_code_looking_or_overlong_topics() -> None:
    kb = await seeded_kb()
    vector_store = await seeded_vector_store()
    for bad_topic in ("def f():\n    return 1", "```python```", "x" * 200):
        llm = FakeLLMClient(
            default_response=json.dumps(
                {"handoff": False, "body": "Explicación.", "topic": bad_topic}
            )
        )
        tutor = _tutor(kb=kb, vector_store=vector_store, llm=llm)

        reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

        assert reply.proposed_memory_topic is None
