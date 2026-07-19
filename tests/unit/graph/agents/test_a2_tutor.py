"""Behavior tests for A2's single-shot native tool path."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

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
    NO_MATERIAL_BODY,
    RETRIEVAL_UNAVAILABLE_BODY,
    UNAVAILABLE_BODY,
    A2Context,
    A2TutorAgent,
    TutorAnswerArguments,
    build_a2_graph,
    search_kb,
)
from tests.fakes.embedding_client import FakeTextEmbeddingClient
from tests.fakes.kb_store import FakeKbStore
from tests.fakes.vector_store import FakeVectorStore

SUBJECT = SubjectId("algebra")
OTHER_SUBJECT = SubjectId("calculus")
TEACHER = UserId("teacher-1")


class ToolCallingFakeChatModel(BaseChatModel):
    """Return queued tool calls while recording each forced binding and prompt."""

    responses: list[AIMessage]
    bindings: list[tuple[tuple[str, ...], str | None]]
    prompts: list[list[BaseMessage]]

    def __init__(self, responses: list[AIMessage]) -> None:
        super().__init__(responses=list(responses), bindings=[], prompts=[])

    @property
    def _llm_type(self) -> str:
        return "tool-calling-fake"

    def _generate(self, messages: list[BaseMessage], **kwargs: Any) -> Any:
        raise AssertionError("A2 should use the runnable returned by bind_tools")

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Any],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, AIMessage]:
        names = tuple(_tool_name(tool) for tool in tools)
        self.bindings.append((names, tool_choice))

        async def respond(messages: Any) -> AIMessage:
            self.prompts.append(list(messages))
            if not self.responses:
                raise AssertionError("fake model ran out of responses")
            return self.responses.pop(0)

        return RunnableLambda(respond)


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


def _tool_name(tool: dict[str, Any] | type | Any) -> str:
    if isinstance(tool, dict):
        return str(tool.get("name", ""))
    if isinstance(tool, type) and issubclass(tool, BaseModel):
        return str(convert_to_openai_tool(tool)["function"]["name"])
    return str(getattr(tool, "name", getattr(tool, "__name__", "")))


def _tool_call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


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
    model: BaseChatModel,
    kb: FakeKbStore,
    vector_store: VectorStore,
    embedding_client: TextEmbeddingClient,
    subject_id: SubjectId = SUBJECT,
) -> A2Context:
    return A2Context(
        subject_id=subject_id,
        chat_model=model,
        kb_store=kb,
        vector_store=vector_store,
        embedding_client=embedding_client,
    )


async def test_a2_graph_forces_one_search_then_one_structured_answer() -> None:
    kb = await _seeded_kb()
    embeddings = RecordingEmbeddingClient()
    vector_store = await _seeded_vector_store()
    model = ToolCallingFakeChatModel(
        [
            _tool_call(
                "search_kb",
                {"query": "definición formal de continuidad"},
                "search-1",
            ),
            _tool_call(
                "TutorAnswerArguments",
                {
                    "body": "La continuidad vincula el límite con el valor de la función.",
                    "handoff": False,
                    "used": [1],
                    "topic": "continuidad de funciones",
                },
                "answer-1",
            ),
        ]
    )
    graph = build_a2_graph(InMemorySaver())

    final = await graph.ainvoke(
        {
            "message": "¿Qué significa que una función sea continua?",
            "assistance_mode": AssistanceMode.NORMAL,
        },
        config={"configurable": {"thread_id": "a2-single-shot"}},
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
    assert model.bindings == [
        (("search_kb",), "search_kb"),
        (("TutorAnswerArguments",), "any"),
    ]
    assert set(search_kb.args) == {"query"}
    assert set(TutorAnswerArguments.model_fields) == {"body", "handoff", "used", "topic"}
    edges = {(edge.source, edge.target) for edge in graph.get_graph().edges}
    assert edges == {
        ("__start__", "search_kb"),
        ("search_kb", "tutor_answer"),
        ("tutor_answer", "__end__"),
    }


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
    model = ToolCallingFakeChatModel(
        [_tool_call("search_kb", {"query": "continuidad"}, "search-1")]
    )
    graph = build_a2_graph(InMemorySaver())

    final = await graph.ainvoke(
        {"message": "¿Qué es continuidad?", "assistance_mode": AssistanceMode.NORMAL},
        config={"configurable": {"thread_id": "a2-isolation"}},
        context=_context(
            model=model,
            kb=kb,
            vector_store=vector_store,
            embedding_client=RecordingEmbeddingClient(),
        ),
    )

    assert final["reply"].body == NO_MATERIAL_BODY
    assert vector_store.searches == [(SUBJECT, 5)]
    assert model.bindings == [(("search_kb",), "search_kb")]


async def test_retrieval_unavailable_still_terminates_without_answer_call() -> None:
    kb = await _seeded_kb()
    model = ToolCallingFakeChatModel(
        [_tool_call("search_kb", {"query": "continuidad"}, "search-1")]
    )
    graph = build_a2_graph(InMemorySaver())

    final = await graph.ainvoke(
        {"message": "¿Qué es continuidad?", "assistance_mode": AssistanceMode.NORMAL},
        config={"configurable": {"thread_id": "a2-retrieval-outage"}},
        context=_context(
            model=model,
            kb=kb,
            vector_store=RecordingVectorStore(unavailable=True),
            embedding_client=RecordingEmbeddingClient(),
        ),
    )

    assert final["reply"].body == RETRIEVAL_UNAVAILABLE_BODY
    assert model.bindings == [(("search_kb",), "search_kb")]


async def test_multiple_search_calls_are_rejected_without_executing_either() -> None:
    kb = await _seeded_kb()
    embeddings = RecordingEmbeddingClient()
    model = ToolCallingFakeChatModel(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "search_kb",
                        "args": {"query": "continuidad"},
                        "id": "search-1",
                        "type": "tool_call",
                    },
                    {
                        "name": "search_kb",
                        "args": {"query": "límites"},
                        "id": "search-2",
                        "type": "tool_call",
                    },
                ],
            )
        ]
    )
    graph = build_a2_graph(InMemorySaver())

    final = await graph.ainvoke(
        {"message": "¿Qué es continuidad?", "assistance_mode": AssistanceMode.NORMAL},
        config={"configurable": {"thread_id": "a2-no-multi-search"}},
        context=_context(
            model=model,
            kb=kb,
            vector_store=await _seeded_vector_store(),
            embedding_client=embeddings,
        ),
    )

    assert final["reply"].body == RETRIEVAL_UNAVAILABLE_BODY
    assert embeddings.calls == []
    assert model.bindings == [(("search_kb",), "search_kb")]


async def test_plain_prose_cannot_bypass_forced_tutor_answer() -> None:
    kb = await _seeded_kb()
    model = ToolCallingFakeChatModel(
        [
            _tool_call("search_kb", {"query": "continuidad"}, "search-1"),
            AIMessage(content="Una respuesta sin la herramienta estructurada."),
        ]
    )
    graph = build_a2_graph(InMemorySaver())

    final = await graph.ainvoke(
        {"message": "¿Qué es continuidad?", "assistance_mode": AssistanceMode.NORMAL},
        config={"configurable": {"thread_id": "a2-forced-answer"}},
        context=_context(
            model=model,
            kb=kb,
            vector_store=await _seeded_vector_store(),
            embedding_client=RecordingEmbeddingClient(),
        ),
    )

    assert final["reply"].body == UNAVAILABLE_BODY
    assert "respuesta sin la herramienta" not in final["reply"].body


async def test_multiple_tutor_answer_calls_use_first_match() -> None:
    kb = await _seeded_kb()
    model = ToolCallingFakeChatModel(
        [
            _tool_call("search_kb", {"query": "continuidad"}, "search-1"),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "TutorAnswerArguments",
                        "args": {
                            "body": "Primera respuesta.",
                            "handoff": False,
                            "used": [1],
                            "topic": None,
                        },
                        "id": "answer-1",
                        "type": "tool_call",
                    },
                    {
                        "name": "TutorAnswerArguments",
                        "args": {
                            "body": "Segunda respuesta.",
                            "handoff": False,
                            "used": [1],
                            "topic": None,
                        },
                        "id": "answer-2",
                        "type": "tool_call",
                    },
                ],
            ),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body.startswith("Primera respuesta.")


async def test_structured_handoff_preserves_specialist_contract() -> None:
    kb = await _seeded_kb()
    model = ToolCallingFakeChatModel(
        [
            _tool_call("search_kb", {"query": "fecha del parcial"}, "search-1"),
            _tool_call(
                "TutorAnswerArguments",
                {"body": "", "handoff": True, "used": [], "topic": None},
                "answer-1",
            ),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Cuándo es el parcial?")

    assert reply.handoff_required is True
    assert reply.body == ""


async def test_guided_and_refuse_modes_shape_the_answer_prompt() -> None:
    for mode, expected in (
        (AssistanceMode.GUIDED_ONLY, "MODO GUIADO"),
        (AssistanceMode.REFUSE_SOLUTION, "MODO RESTRINGIDO"),
    ):
        kb = await _seeded_kb()
        model = ToolCallingFakeChatModel(
            [
                _tool_call("search_kb", {"query": "ejercicio de continuidad"}, "search-1"),
                _tool_call(
                    "TutorAnswerArguments",
                    {"body": "Pista conceptual.", "handoff": False, "used": [1], "topic": None},
                    "answer-1",
                ),
            ]
        )
        tutor = A2TutorAgent(
            chat_model=model,
            kb_store=kb,
            vector_store=await _seeded_vector_store(),
            embedding_client=RecordingEmbeddingClient(),
        )

        reply = await tutor.handle(
            subject_id=SUBJECT,
            message="Dame la solución del ejercicio.",
            assistance_mode=mode,
        )

        answer_prompt = "\n".join(str(message.content) for message in model.prompts[1])
        assert expected in answer_prompt
        assert reply.requested_assistance_mode is mode


async def test_current_message_code_is_dynamic_answer_context_not_retrieval_text() -> None:
    kb = await _seeded_kb()
    model = ToolCallingFakeChatModel(
        [
            _tool_call("search_kb", {"query": "error de retorno"}, "search-1"),
            _tool_call(
                "TutorAnswerArguments",
                {"body": "Revisá el retorno.", "handoff": False, "used": [1], "topic": None},
                "answer-1",
            ),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,
        kb_store=kb,
        vector_store=await _seeded_vector_store(),
        embedding_client=RecordingEmbeddingClient(),
    )

    await tutor.handle(
        subject_id=SUBJECT,
        message="¿Por qué falla? [código validado del mensaje actual]",
        validated_code=ValidatedCode(text="def secret_impl():\n    return missing_name"),
    )

    search_prompt = "\n".join(str(message.content) for message in model.prompts[0])
    answer_prompt = "\n".join(str(message.content) for message in model.prompts[1])
    assert "secret_impl" not in search_prompt
    assert "Código validado del mensaje actual:" in answer_prompt
    assert "def secret_impl():\n    return missing_name" in answer_prompt


async def test_invalid_memory_topics_are_dropped_after_structured_answer() -> None:
    for topic in ("def f():\n    return 1", "```python```", "x" * 200):
        kb = await _seeded_kb()
        model = ToolCallingFakeChatModel(
            [
                _tool_call("search_kb", {"query": "continuidad"}, "search-1"),
                _tool_call(
                    "TutorAnswerArguments",
                    {"body": "Explicación.", "handoff": False, "used": [1], "topic": topic},
                    "answer-1",
                ),
            ]
        )
        tutor = A2TutorAgent(
            chat_model=model,
            kb_store=kb,
            vector_store=await _seeded_vector_store(),
            embedding_client=RecordingEmbeddingClient(),
        )

        reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

        assert reply.proposed_memory_topic is None


async def test_current_message_code_cannot_be_echo_stored_as_memory_topic() -> None:
    kb = await _seeded_kb()
    model = ToolCallingFakeChatModel(
        [
            _tool_call("search_kb", {"query": "salida de consola"}, "search-1"),
            _tool_call(
                "TutorAnswerArguments",
                {
                    "body": "Revisá la llamada.",
                    "handoff": False,
                    "used": [1],
                    "topic": "print('private-fragment')",
                },
                "answer-1",
            ),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,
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
    model = ToolCallingFakeChatModel(
        [
            _tool_call("search_kb", {"query": "sentencia return"}, "search-1"),
            _tool_call(
                "TutorAnswerArguments",
                {
                    "body": "Revisá qué valor devuelve la función.",
                    "handoff": False,
                    "used": [1],
                    "topic": "return",
                },
                "answer-1",
            ),
        ]
    )
    tutor = A2TutorAgent(
        chat_model=model,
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
