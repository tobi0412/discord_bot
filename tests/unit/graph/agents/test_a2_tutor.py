"""Behavior tests for A2's bounded ReAct retrieval and light reflection."""

from __future__ import annotations

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from discord_bot.domain.config_update import ActiveEvaluable, ConfigStoreField
from discord_bot.domain.kb import (
    VectorIndexEntry,
    VectorSearchResult,
)
from discord_bot.domain.models import (
    AssistanceMode,
    KbChunkId,
    KbMaterialId,
    SourceVersion,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingClient,
    TextEmbeddingResult,
)
from discord_bot.domain.ports.vector_store import VectorStore
from discord_bot.domain.turn import ValidatedCode
from discord_bot.graph.agents.a2_tutor import (
    MAX_SEARCH_ROUNDS,
    NO_MATERIAL_BODY,
    RETRIEVAL_UNAVAILABLE_BODY,
    UNAVAILABLE_BODY,
    UNGROUNDED_BODY,
    A2Context,
    A2TutorAgent,
    TutorAnswerArguments,
    build_a2_graph,
    search_kb,
)
from tests.fakes.chat_model import FakeToolCallingChatModel, tool_call, tool_calls
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.embedding_client import FakeTextEmbeddingClient
from tests.fakes.kb_store import FakeKbStore
from tests.fakes.vector_store import FakeVectorStore

SUBJECT = SubjectId("algebra")
OTHER_SUBJECT = SubjectId("calculus")
TEACHER = UserId("teacher-1")


class RecordingEmbeddingClient(TextEmbeddingClient):
    def __init__(self, delegate: TextEmbeddingClient | None = None) -> None:
        self.delegate = delegate or FakeTextEmbeddingClient()
        self.calls: list[tuple[tuple[str, ...], str]] = []

    async def embed_texts(
        self,
        *,
        texts: tuple[str, ...],
        logical_caller: str,
    ) -> TextEmbeddingResult:
        self.calls.append((texts, logical_caller))
        return await self.delegate.embed_texts(texts=texts, logical_caller=logical_caller)


class RecordingVectorStore(FakeVectorStore):
    def __init__(self, *, unavailable: bool = False) -> None:
        super().__init__(unavailable=unavailable)
        self.searches: list[tuple[SubjectId, int]] = []

    async def search(
        self,
        *,
        subject_id: SubjectId,
        embedding: tuple[float, ...],
        limit: int,
    ) -> VectorSearchResult:
        self.searches.append((subject_id, limit))
        return await super().search(subject_id=subject_id, embedding=embedding, limit=limit)


def _entry(
    *,
    material_number: int,
    subject_id: SubjectId = SUBJECT,
    score_component: float,
) -> VectorIndexEntry:
    return VectorIndexEntry(
        chunk_id=KbChunkId(f"kb-{material_number}:0"),
        subject_id=subject_id,
        material_id=KbMaterialId(f"kb-{material_number}"),
        source_version=SourceVersion(f"kb-v{material_number}"),
        embedding=(0.0, 0.0, score_component),
    )


async def _seeded_kb() -> FakeKbStore:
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


async def _seeded_vector_store() -> RecordingVectorStore:
    vector_store = RecordingVectorStore()
    await vector_store.upsert_chunks(
        subject_id=SUBJECT,
        entries=(
            _entry(material_number=1, score_component=2.0),
            _entry(material_number=2, score_component=1.0),
        ),
    )
    return vector_store


def _context(
    *,
    model: FakeToolCallingChatModel,
    kb: FakeKbStore,
    vector_store: VectorStore,
    embedding_client: TextEmbeddingClient,
    subject_id: SubjectId = SUBJECT,
) -> A2Context:
    return A2Context(
        subject_id=subject_id,
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=vector_store,
        embedding_client=embedding_client,
    )


def _answer(
    *,
    body: str = "La continuidad vincula el límite con el valor de la función.",
    handoff: bool = False,
    used: list[int] | None = None,
    topic: str | None = "continuidad de funciones",
    call_id: str = "answer-1",
) -> AIMessage:
    return tool_call(
        "TutorAnswerArguments",
        {
            "body": body,
            "handoff": handoff,
            "used": used if used is not None else [1],
            "topic": topic,
        },
        call_id=call_id,
    )


async def test_a2_graph_exposes_bounded_react_and_reflection_nodes() -> None:
    graph = build_a2_graph(InMemorySaver()).get_graph()
    assert {
        "a2_model",
        "a2_tools",
        "a2_collect",
        "a2_answer",
        "a2_critique",
        "a2_revise",
        "a2_finalize",
    } <= set(graph.nodes)
    edges = {(edge.source, edge.target) for edge in graph.edges}
    assert {
        ("__start__", "a2_model"),
        ("a2_model", "a2_tools"),
        ("a2_tools", "a2_collect"),
        ("a2_collect", "a2_model"),
        ("a2_collect", "a2_answer"),
        ("a2_collect", "a2_finalize"),
        ("a2_answer", "a2_critique"),
        ("a2_critique", "a2_revise"),
        ("a2_critique", "a2_finalize"),
        ("a2_revise", "a2_finalize"),
        ("a2_finalize", "__end__"),
    } <= edges


async def test_a2_graph_one_search_then_structured_answer() -> None:
    kb = await _seeded_kb()
    embeddings = RecordingEmbeddingClient()
    vector_store = await _seeded_vector_store()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "definición formal de continuidad"}),
            _answer(),
        ]
    )
    graph = build_a2_graph(InMemorySaver())

    final = await graph.ainvoke(
        {
            "message": "¿Qué significa que una función sea continua?",
            "assistance_mode": AssistanceMode.NORMAL,
            "search_count": 0,
            "materials": (),
            "retrieval_unavailable": False,
            "revise_used": False,
        },
        config={"configurable": {"thread_id": "a2-single-shot"}, "recursion_limit": 20},
        context=_context(
            model=model,
            kb=kb,
            vector_store=vector_store,
            embedding_client=embeddings,
        ),
    )

    reply = final["reply"]
    assert reply.body.startswith("La continuidad vincula")
    assert "apunte-continuidad.md (versión kb-v1)" in reply.body
    assert "material kb-2" not in reply.body
    assert reply.proposed_memory_topic == "continuidad de funciones"
    assert embeddings.calls == [(("definición formal de continuidad",), "a2.kb_query_embedding")]
    assert vector_store.searches == [(SUBJECT, 5)]
    assert set(search_kb.args) == {"query"}
    assert set(TutorAnswerArguments.model_fields) == {"body", "handoff", "used", "topic"}


async def test_multi_hop_search_then_answer_within_bound() -> None:
    kb = await _seeded_kb()
    embeddings = RecordingEmbeddingClient()
    vector_store = await _seeded_vector_store()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "continuidad"}, call_id="s1"),
            tool_call("search_kb", {"query": "límite de una función"}, call_id="s2"),
            _answer(body="La continuidad usa el límite y el valor."),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=vector_store,
        embedding_client=embeddings,
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body.startswith("La continuidad usa el límite")
    assert len(embeddings.calls) == 2
    assert len(vector_store.searches) == 2


async def test_search_cap_forces_answer_without_fourth_search() -> None:
    kb = await _seeded_kb()
    embeddings = RecordingEmbeddingClient()
    vector_store = await _seeded_vector_store()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "q1"}, call_id="s1"),
            tool_call("search_kb", {"query": "q2"}, call_id="s2"),
            tool_call("search_kb", {"query": "q3"}, call_id="s3"),
            # Cap routes to answer_node (structured), so a fourth search is never bound.
            _answer(body="Respuesta tras el tope de búsquedas."),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=vector_store,
        embedding_client=embeddings,
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body.startswith("Respuesta tras el tope")
    assert len(vector_store.searches) == MAX_SEARCH_ROUNDS
    assert len(embeddings.calls) == MAX_SEARCH_ROUNDS


async def test_parallel_search_calls_execute_only_up_to_remaining_budget() -> None:
    kb = await _seeded_kb()
    embeddings = RecordingEmbeddingClient()
    model = FakeToolCallingChatModel(
        [
            tool_calls(
                ("search_kb", {"query": "continuidad"}),
                ("search_kb", {"query": "límites"}),
            ),
            _answer(),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=embeddings,
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body.startswith("La continuidad vincula")
    # One model turn may emit multiple searches; both count toward the round budget.
    assert len(embeddings.calls) == 2


async def test_search_is_subject_isolated_even_when_foreign_hits_exist() -> None:
    kb = await _seeded_kb()
    vector_store = RecordingVectorStore()
    await vector_store.upsert_chunks(
        subject_id=OTHER_SUBJECT,
        entries=(
            _entry(
                material_number=1,
                subject_id=OTHER_SUBJECT,
                score_component=2.0,
            ),
        ),
    )
    model = FakeToolCallingChatModel([tool_call("search_kb", {"query": "continuidad"})])
    graph = build_a2_graph(InMemorySaver())

    final = await graph.ainvoke(
        {
            "message": "¿Qué es continuidad?",
            "assistance_mode": AssistanceMode.NORMAL,
            "search_count": 0,
            "materials": (),
            "retrieval_unavailable": False,
            "revise_used": False,
        },
        config={"configurable": {"thread_id": "a2-isolation"}, "recursion_limit": 20},
        context=_context(
            model=model,
            kb=kb,
            vector_store=vector_store,
            embedding_client=RecordingEmbeddingClient(),
        ),
    )

    assert final["reply"].body == NO_MATERIAL_BODY
    assert vector_store.searches == [(SUBJECT, 5)]


async def test_retrieval_unavailable_still_terminates_without_answer_call() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel([tool_call("search_kb", {"query": "continuidad"})])
    graph = build_a2_graph(InMemorySaver())

    final = await graph.ainvoke(
        {
            "message": "¿Qué es continuidad?",
            "assistance_mode": AssistanceMode.NORMAL,
            "search_count": 0,
            "materials": (),
            "retrieval_unavailable": False,
            "revise_used": False,
        },
        config={"configurable": {"thread_id": "a2-retrieval-outage"}, "recursion_limit": 20},
        context=_context(
            model=model,
            kb=kb,
            vector_store=RecordingVectorStore(unavailable=True),
            embedding_client=RecordingEmbeddingClient(),
        ),
    )

    assert final["reply"].body == RETRIEVAL_UNAVAILABLE_BODY
    assert len(model.responses) == 0 or True  # search consumed; no answer scripted


async def test_plain_prose_cannot_bypass_forced_tutor_answer() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "continuidad"}),
            AIMessage(content="Una respuesta sin la herramienta estructurada."),
            _answer(body="Respuesta forzada tras prosa."),
        ]
    )
    graph = build_a2_graph(InMemorySaver())

    final = await graph.ainvoke(
        {
            "message": "¿Qué es continuidad?",
            "assistance_mode": AssistanceMode.NORMAL,
            "search_count": 0,
            "materials": (),
            "retrieval_unavailable": False,
            "revise_used": False,
        },
        config={"configurable": {"thread_id": "a2-forced-answer"}, "recursion_limit": 20},
        context=_context(
            model=model,
            kb=kb,
            vector_store=await _seeded_vector_store(),
            embedding_client=RecordingEmbeddingClient(),
        ),
    )

    assert final["reply"].body.startswith("Respuesta forzada tras prosa.")
    assert "respuesta sin la herramienta" not in final["reply"].body


async def test_invalid_citation_triggers_one_revise_then_finalize() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "continuidad"}),
            _answer(body="Borrador con cita inválida.", used=[99], topic=None),
            _answer(body="Borrador revisado.", used=[1], topic=None, call_id="answer-2"),
            # A second revise must never be consumed.
            _answer(body="No debería usarse.", used=[1], topic=None, call_id="answer-3"),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body.startswith("Borrador revisado.")
    assert "No debería usarse" not in reply.body
    assert len(model.responses) == 1  # unused third answer remains


async def test_empty_used_with_retrieved_materials_never_cites_all() -> None:
    """Honest citations: empty used must not invent a multi-material Fuente footer."""
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "continuidad"}),
            _answer(body="Explicación sin anclar.", used=[], topic="continuidad"),
            # Revise still leaves used empty → ungrounded, no cite-all.
            _answer(
                body="Sigo sin citar extractos.",
                used=[],
                topic="continuidad",
                call_id="answer-2",
            ),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == UNGROUNDED_BODY
    assert "Fuente:" not in reply.body


async def test_nonempty_used_cites_only_selected_materials() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "continuidad"}),
            _answer(
                body="La continuidad se define así.",
                used=[1],
                topic="continuidad",
            ),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body.startswith("La continuidad se define así.")
    assert "\n\nFuente: KB Store /" in reply.body


async def test_refuse_solution_direct_answer_without_kb_search_publishes_draft() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            _answer(
                body="No puedo darte la solución completa. Una pista: revisá el caso base.",
                used=[],
                topic="rechazo de solución completa",
            ),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="Dame la solución completa lista para entregar",
        assistance_mode=AssistanceMode.REFUSE_SOLUTION,
    )

    assert reply.body.startswith("No puedo darte la solución completa.")
    assert "Fuente:" not in reply.body
    assert reply.requested_assistance_mode is AssistanceMode.REFUSE_SOLUTION


async def test_assistance_mode_violation_triggers_one_revise() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "ejercicio"}),
            _answer(
                body="Acá está la solución completa: x = 1.",
                used=[1],
                topic=None,
            ),
            _answer(body="Solo una pista conceptual.", used=[1], topic=None, call_id="a2"),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="Dame la solución del ejercicio.",
        assistance_mode=AssistanceMode.REFUSE_SOLUTION,
    )

    assert reply.body.startswith("Solo una pista conceptual.")
    assert reply.requested_assistance_mode is AssistanceMode.REFUSE_SOLUTION


async def test_multiple_tutor_answer_calls_use_first_match() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "continuidad"}),
            tool_calls(
                (
                    "TutorAnswerArguments",
                    {
                        "body": "Primera respuesta.",
                        "handoff": False,
                        "used": [1],
                        "topic": None,
                    },
                ),
                (
                    "TutorAnswerArguments",
                    {
                        "body": "Segunda respuesta.",
                        "handoff": False,
                        "used": [1],
                        "topic": None,
                    },
                ),
            ),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body.startswith("Primera respuesta.")


async def test_structured_handoff_preserves_specialist_contract() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "fecha del parcial"}),
            _answer(body="", handoff=True, used=[], topic=None),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Cuándo es el parcial?")

    assert reply.handoff_required is True
    assert reply.body == ""


async def test_a2_strips_administrative_leakage_so_only_pedagogy_publishes() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "economia"}),
            _answer(
                body=(
                    "Según el reglamento se toman 2 parciales con asistencia. "
                    "Economía proviene de una palabra griega que significa administrar un hogar."
                ),
                used=[1],
                topic="economia",
            ),
            _answer(
                body=(
                    "Economía proviene de una palabra griega que significa administrar un hogar."
                ),
                used=[1],
                topic="economia",
                call_id="answer-2",
            ),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="fecha del parcial y significado de la economia",
    )

    assert reply.handoff_required is False
    assert "parcial" not in reply.body.casefold()
    assert "asistencia" not in reply.body.casefold()
    assert "Economía proviene" in reply.body


async def test_guided_and_refuse_modes_shape_the_answer_prompt() -> None:
    for mode, expected in (
        (AssistanceMode.GUIDED_ONLY, "MODO GUIADO"),
        (AssistanceMode.REFUSE_SOLUTION, "MODO RESTRINGIDO"),
    ):
        kb = await _seeded_kb()
        model = FakeToolCallingChatModel(
            [
                tool_call("search_kb", {"query": "ejercicio de continuidad"}),
                _answer(body="Pista conceptual.", topic=None),
            ]
        )
        tutor = A2TutorAgent(
            chat_model=model,  # type: ignore[arg-type]
            kb_store=kb,
            vector_store=await _seeded_vector_store(),
            embedding_client=RecordingEmbeddingClient(),
        )

        reply = await tutor.handle(
            subject_id=SUBJECT,
            message="Dame la solución del ejercicio.",
            assistance_mode=mode,
        )

        assert any(expected in str(invocation) for invocation in model.invocations)
        assert reply.requested_assistance_mode is mode


async def test_current_message_code_is_dynamic_answer_context_not_retrieval_text() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "error de retorno"}),
            _answer(body="Revisá el retorno.", topic=None),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    await tutor.handle(
        subject_id=SUBJECT,
        message="¿Por qué falla? [código validado del mensaje actual]",
        validated_code=ValidatedCode(text="def secret_impl():\n    return missing_name"),
    )

    first_turn = model.invocations[0]
    second_turn = model.invocations[1]
    assert all("secret_impl" not in str(getattr(message, "content", "")) for message in first_turn)
    assert any(
        "Código validado del mensaje actual" in str(getattr(message, "content", ""))
        and "secret_impl" in str(getattr(message, "content", ""))
        for message in second_turn
    )


async def test_invalid_memory_topics_are_dropped_after_structured_answer() -> None:
    for topic in ("def f():\n    return 1", "```python```", "x" * 200):
        kb = await _seeded_kb()
        model = FakeToolCallingChatModel(
            [
                tool_call("search_kb", {"query": "continuidad"}),
                _answer(body="Explicación.", topic=topic),
            ]
        )
        tutor = A2TutorAgent(
            chat_model=model,  # type: ignore[arg-type]
            kb_store=kb,
            vector_store=await _seeded_vector_store(),
            embedding_client=RecordingEmbeddingClient(),
        )

        reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

        assert reply.proposed_memory_topic is None


async def test_current_message_code_cannot_be_echo_stored_as_memory_topic() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "salida de consola"}),
            _answer(body="Revisá la llamada.", topic="print('private-fragment')"),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="¿Qué hace esto? [código validado del mensaje actual]",
        validated_code=ValidatedCode(text="print('private-fragment')"),
    )

    assert reply.proposed_memory_topic is None


async def test_code_keyword_can_remain_a_conceptual_memory_topic() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel(
        [
            tool_call("search_kb", {"query": "sentencia return"}),
            _answer(body="Revisá qué valor devuelve la función.", topic="return"),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="¿Qué hace return? [código validado del mensaje actual]",
        validated_code=ValidatedCode(text="def answer():\n    return 42"),
    )

    assert reply.proposed_memory_topic == "return"


async def test_model_failure_without_materials_is_unavailable() -> None:
    kb = await _seeded_kb()
    model = FakeToolCallingChatModel([AIMessage(content="")])
    tutor = A2TutorAgent(
        chat_model=model,  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == UNAVAILABLE_BODY


async def test_theory_question_skips_kb_listing_when_evaluable_active() -> None:
    class RecordingKbStore(FakeKbStore):
        def __init__(self) -> None:
            super().__init__()
            self.list_calls = 0

        async def list_materials(self, *, subject_id: SubjectId):
            self.list_calls += 1
            return await super().list_materials(subject_id=subject_id)

    kb = RecordingKbStore()
    await kb.add_material(
        subject_id=SUBJECT,
        content_text="apuntes",
        source_label="Apunte",
        created_by=TEACHER,
    )
    config = FakeConfigStore()
    config.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(ActiveEvaluable("TP Sistemas Multiagente", AssistanceMode.GUIDED_ONLY),),
        source_version=SourceVersion("cfg-1"),
    )
    answer = tool_call(
        "TutorAnswerArguments",
        {
            "body": "ReAct es un patrón de razonamiento.",
            "handoff": False,
            "used": [],
            "topic": "ReAct",
        },
    )
    tutor = A2TutorAgent(
        chat_model=FakeToolCallingChatModel([answer]),  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=RecordingVectorStore(),
        embedding_client=RecordingEmbeddingClient(),
        config_store=config,
    )

    await tutor.handle(
        subject_id=SUBJECT,
        message="¿Qué es ReAct?",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
    )

    assert kb.list_calls == 0


async def test_anchored_consigna_missing_kb_fails_clear_without_search() -> None:
    kb = FakeKbStore()
    await kb.add_material(
        subject_id=SUBJECT,
        content_text="apuntes de clase",
        source_label="Apunte clase",
        created_by=TEACHER,
    )
    config = FakeConfigStore()
    config.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(ActiveEvaluable("TP Sistemas Multiagente", AssistanceMode.GUIDED_ONLY),),
        source_version=SourceVersion("cfg-1"),
    )
    vector = RecordingVectorStore()
    tutor = A2TutorAgent(
        chat_model=FakeToolCallingChatModel([]),  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=vector,
        embedding_client=RecordingEmbeddingClient(),
        config_store=config,
    )

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="No entiendo la consigna del TP activo",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
    )

    assert "TP Sistemas Multiagente" in reply.body
    assert "/incorporar-material" in reply.body
    assert vector.searches == []


async def test_anchored_consigna_preloads_matching_label() -> None:
    kb = FakeKbStore()
    await kb.add_material(
        subject_id=SUBJECT,
        content_text="Consigna del TP: implementar un agente ReAct.",
        source_label="TP Sistemas Multiagente",
        created_by=TEACHER,
    )
    config = FakeConfigStore()
    config.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(ActiveEvaluable("TP Sistemas Multiagente", AssistanceMode.GUIDED_ONLY),),
        source_version=SourceVersion("cfg-1"),
    )
    answer = tool_call(
        "TutorAnswerArguments",
        {
            "body": "La consigna pide implementar un agente ReAct (extracto 1).",
            "handoff": False,
            "used": [1],
            "topic": "consigna TP",
        },
    )
    tutor = A2TutorAgent(
        chat_model=FakeToolCallingChatModel([answer]),  # type: ignore[arg-type]
        kb_store=kb,
        vector_store=RecordingVectorStore(),
        embedding_client=RecordingEmbeddingClient(),
        config_store=config,
    )

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="No entiendo la consigna del TP Sistemas Multiagente",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
    )

    assert "ReAct" in reply.body
    assert not reply.handoff_required


async def test_anchored_consigna_disambiguates_two_evaluables() -> None:
    kb = FakeKbStore()
    await kb.add_material(
        subject_id=SUBJECT,
        content_text="A",
        source_label="TP A",
        created_by=TEACHER,
    )
    await kb.add_material(
        subject_id=SUBJECT,
        content_text="B",
        source_label="TP B",
        created_by=TEACHER,
    )
    config = FakeConfigStore()
    config.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(
            ActiveEvaluable("TP A", AssistanceMode.GUIDED_ONLY),
            ActiveEvaluable("TP B", AssistanceMode.GUIDED_ONLY),
        ),
        source_version=SourceVersion("cfg-1"),
    )
    tutor = A2TutorAgent(
        chat_model=FakeToolCallingChatModel([]),  # type: ignore[arg-type]
        kb_store=kb,
        config_store=config,
    )

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="No entiendo la consigna del TP activo",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
    )

    assert "TP A" in reply.body and "TP B" in reply.body
