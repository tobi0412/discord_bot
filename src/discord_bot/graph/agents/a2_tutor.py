"""A2 tutor agent — single-shot native retrieval and structured answer tools."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, TypedDict, cast

from langchain.tools import ToolRuntime, tool
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime, get_runtime
from pydantic import BaseModel, ConfigDict

from discord_bot.domain.models import (
    AssistanceMode,
    KbMaterial,
    SpecialistReply,
    SubjectId,
    ValidatedCode,
    VectorSearchCompleted,
)
from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingClient,
    TextEmbeddingsCreated,
)
from discord_bot.domain.ports.kb_store import KbStore
from discord_bot.domain.ports.vector_store import VectorStore
from discord_bot.graph.tool_calling import invoke_tool_model, validated_tool_arguments

SEARCH_LIMIT = 5
DEFAULT_MAX_CHARS_PER_MATERIAL = 1500
MAX_TOPIC_CHARS = 80
_NATURAL_LANGUAGE_TOPIC = re.compile(r"^[^\W\d_]+(?:\s+[^\W\d_]+)*$", re.UNICODE)

NO_MATERIAL_BODY = (
    "Todavía no tengo material de la cátedra cargado para esta materia, así que "
    "no puedo responder con fuentes oficiales. Consultá los apuntes de la cátedra "
    "o pedile a tu docente que incorpore el material."
)

UNAVAILABLE_BODY = (
    "No puedo preparar una explicación en este momento. Volvé a intentarlo en unos minutos."
)

RETRIEVAL_UNAVAILABLE_BODY = (
    "No puedo recuperar material de la cátedra en este momento. Volvé a intentarlo en unos minutos."
)

_SEARCH_SYSTEM = (
    "Formulá una única consulta semántica breve para recuperar material pedagógico "
    "relevante al mensaje del estudiante. Debés llamar exactamente una vez a "
    "search_kb. No respondas la consulta ni hagas búsquedas adicionales."
)

_TUTOR_SYSTEM = (
    "Sos el tutor pedagógico de una materia universitaria. Respondé SOLO con la "
    "información de los extractos de la base de conocimiento provistos; no inventes "
    "fuentes ni contenido de la cátedra. Explicá conceptos, interpretá consignas sin "
    "oficializarlas, orientá sobre código y generá quizzes o checklists formativos. "
    "Nunca des una solución completa lista para entregar, nunca corrijas oficialmente "
    "ni asignes notas. Debés llamar exactamente una vez a tutor_answer con los cuatro "
    "campos pedidos y sin agregar prosa fuera de la herramienta. handoff=true si el "
    "mensaje es administrativo, feedback de la cursada, fuera del alcance de la "
    "materia o una situación de riesgo personal; en ese caso body debe estar vacío. "
    "used contiene los números de extracto utilizados. topic es una frase corta sin "
    "código sobre el tema trabajado, o null."
)

_MODE_INSTRUCTIONS: dict[AssistanceMode, str] = {
    AssistanceMode.GUIDED_ONLY: (
        "\nMODO GUIADO: hay una evaluación activa. Limitate a diagnóstico y pistas; "
        "no des la implementación final ni una respuesta corregida completa."
    ),
    AssistanceMode.REFUSE_SOLUTION: (
        "\nMODO RESTRINGIDO: hay una evaluación activa estricta. Si piden una solución "
        "lista para entregar, rechazá brevemente y ofrecé como máximo UNA pista "
        "conceptual; no des pasos completos ni código final."
    ),
}


@dataclass(frozen=True, slots=True)
class A2Context:
    """Per-invocation isolation key, model, and read-only retrieval dependencies."""

    subject_id: SubjectId
    chat_model: BaseChatModel
    kb_store: KbStore
    vector_store: VectorStore | None
    embedding_client: TextEmbeddingClient | None
    validated_code: ValidatedCode | None = None
    max_chars_per_material: int = DEFAULT_MAX_CHARS_PER_MATERIAL


@dataclass(frozen=True, slots=True)
class _SearchCompleted:
    materials: tuple[KbMaterial, ...]


@dataclass(frozen=True, slots=True)
class _SearchUnavailable:
    pass


_SearchOutcome = _SearchCompleted | _SearchUnavailable


class A2State(TypedDict, total=False):
    """Single-turn A2 state: input, retrieval artifact, and candidate reply."""

    message: str
    assistance_mode: AssistanceMode
    search_outcome: _SearchOutcome
    reply: SpecialistReply


class _SearchToolState(TypedDict):
    messages: list[BaseMessage]


class SearchKbArguments(BaseModel):
    """One model-formulated semantic KB query."""

    model_config = ConfigDict(strict=True)

    query: str


class TutorAnswerArguments(BaseModel):
    """A2's single structured candidate answer."""

    model_config = ConfigDict(strict=True)

    body: str
    handoff: bool
    used: list[int]
    topic: str | None


@tool(response_format="content_and_artifact")
async def search_kb(
    query: str,
    runtime: ToolRuntime[Any, Any],
) -> tuple[str, _SearchOutcome]:
    """Search the current subject's pedagogical KB using one semantic query."""
    context = cast(A2Context, runtime.context)
    if not query.strip() or context.vector_store is None or context.embedding_client is None:
        return ("retrieval unavailable", _SearchUnavailable())
    try:
        embedding_result = await context.embedding_client.embed_texts(
            texts=(query.strip(),),
            logical_caller="a2.kb_query_embedding",
        )
        if (
            not isinstance(embedding_result, TextEmbeddingsCreated)
            or len(embedding_result.embeddings) != 1
        ):
            return ("retrieval unavailable", _SearchUnavailable())

        search_result = await context.vector_store.search(
            subject_id=context.subject_id,
            embedding=embedding_result.embeddings[0],
            limit=SEARCH_LIMIT,
        )
        if not isinstance(search_result, VectorSearchCompleted):
            return ("retrieval unavailable", _SearchUnavailable())
        if not search_result.hits:
            return ("no materials found", _SearchCompleted(materials=()))

        materials = await context.kb_store.list_materials(subject_id=context.subject_id)
    except Exception:
        return ("retrieval unavailable", _SearchUnavailable())

    canonical = {
        (material.material_id, material.source_version): material for material in materials
    }
    selected: list[KbMaterial] = []
    seen: set[tuple[object, object]] = set()
    for hit in search_result.hits:
        if hit.subject_id != context.subject_id:
            continue
        key = (hit.material_id, hit.source_version)
        if key in seen:
            continue
        material = canonical.get(key)
        if material is None:
            continue
        selected.append(material)
        seen.add(key)
        if len(selected) >= SEARCH_LIMIT:
            break
    return (
        f"retrieved {len(selected)} materials",
        _SearchCompleted(materials=tuple(selected)),
    )


@tool
def tutor_answer(
    body: str,
    handoff: bool,
    used: list[int],
    topic: str | None,
) -> None:
    """Return A2's structured answer; this schema is read but never executed."""
    raise RuntimeError("tutor_answer is a forced structured-output tool and must not execute")


_SEARCH_TOOL_NODE = ToolNode([search_kb])


async def search_kb_node(
    state: A2State,
    config: RunnableConfig,
) -> dict[str, _SearchOutcome]:
    """Force and execute exactly one model-formulated KB query."""
    # This node needs RunnableConfig to pass the current Runtime into ToolNode,
    # so retrieve the same injected Runtime from LangGraph's execution context.
    runtime = get_runtime(A2Context)
    response = await invoke_tool_model(
        model=runtime.context.chat_model,
        tools=(search_kb,),
        tool_choice="search_kb",
        messages=(
            SystemMessage(content=_SEARCH_SYSTEM),
            HumanMessage(content=state["message"]),
        ),
    )
    if response is None:
        return {"search_outcome": _SearchUnavailable()}
    if (
        validated_tool_arguments(
            response,
            tool_name="search_kb",
            schema=SearchKbArguments,
        )
        is None
    ):
        return {"search_outcome": _SearchUnavailable()}

    tool_input: _SearchToolState = {"messages": [response]}
    try:
        result = await _SEARCH_TOOL_NODE.ainvoke(tool_input, config=config)
    except Exception:
        return {"search_outcome": _SearchUnavailable()}
    tool_messages = result.get("messages", ())
    if len(tool_messages) != 1 or not isinstance(tool_messages[0], ToolMessage):
        return {"search_outcome": _SearchUnavailable()}
    artifact = tool_messages[0].artifact
    if not isinstance(artifact, (_SearchCompleted, _SearchUnavailable)):
        return {"search_outcome": _SearchUnavailable()}
    return {"search_outcome": artifact}


async def tutor_answer_node(
    state: A2State,
    runtime: Runtime[A2Context],
) -> dict[str, SpecialistReply]:
    """Force one structured answer from the retrieved material, then terminate."""
    assistance_mode = state.get("assistance_mode", AssistanceMode.NORMAL)
    outcome = state.get("search_outcome", _SearchUnavailable())
    if isinstance(outcome, _SearchUnavailable):
        return {
            "reply": SpecialistReply(
                body=RETRIEVAL_UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }
    if not outcome.materials:
        return {
            "reply": SpecialistReply(
                body=NO_MATERIAL_BODY,
                handoff_required=False,
            )
        }

    response = await invoke_tool_model(
        model=runtime.context.chat_model,
        tools=(tutor_answer,),
        tool_choice="tutor_answer",
        messages=_answer_messages(
            message=state["message"],
            materials=outcome.materials,
            assistance_mode=assistance_mode,
            max_chars_per_material=runtime.context.max_chars_per_material,
            validated_code=runtime.context.validated_code,
        ),
    )
    parsed = validated_tool_arguments(
        response,
        tool_name="tutor_answer",
        schema=TutorAnswerArguments,
    )
    if parsed is None:
        return {
            "reply": SpecialistReply(
                body=UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }
    if parsed.handoff:
        return {"reply": SpecialistReply(body="", handoff_required=True)}
    if not parsed.body.strip():
        return {
            "reply": SpecialistReply(
                body=UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }

    cited = _cited_materials(outcome.materials, tuple(parsed.used))
    return {
        "reply": SpecialistReply(
            body=f"{parsed.body.strip()}\n\n{_citation_line(cited)}",
            handoff_required=False,
            requested_assistance_mode=assistance_mode,
            proposed_memory_topic=_validated_topic(
                parsed.topic,
                validated_code=runtime.context.validated_code,
            ),
        )
    }


def build_a2_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[A2State, A2Context, A2State, A2State]:
    """Compile the explicit single-shot ``search_kb -> tutor_answer`` subgraph."""
    graph: StateGraph[A2State, A2Context, A2State, A2State] = StateGraph(
        A2State,
        context_schema=A2Context,
    )
    graph.add_node("search_kb", search_kb_node)
    graph.add_node("tutor_answer", tutor_answer_node)
    graph.add_edge(START, "search_kb")
    graph.add_edge("search_kb", "tutor_answer")
    graph.add_edge("tutor_answer", END)
    return graph.compile(checkpointer=checkpointer)


class A2TutorAgent:
    """Specialist-compatible wrapper around A2's native tool subgraph."""

    def __init__(
        self,
        *,
        chat_model: BaseChatModel,
        kb_store: KbStore,
        vector_store: VectorStore | None = None,
        embedding_client: TextEmbeddingClient | None = None,
        max_chars_per_material: int = DEFAULT_MAX_CHARS_PER_MATERIAL,
    ) -> None:
        self._chat_model = chat_model
        self._kb_store = kb_store
        self._vector_store = vector_store
        self._embedding_client = embedding_client
        self._max_chars_per_material = max_chars_per_material
        self._graph = build_a2_graph()

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        context = A2Context(
            subject_id=subject_id,
            chat_model=self._chat_model,
            kb_store=self._kb_store,
            vector_store=self._vector_store,
            embedding_client=self._embedding_client,
            validated_code=validated_code,
            max_chars_per_material=self._max_chars_per_material,
        )
        final = cast(
            A2State,
            await self._graph.ainvoke(
                {"message": message, "assistance_mode": assistance_mode},
                context=context,
            ),
        )
        return final["reply"]


def _answer_messages(
    *,
    message: str,
    materials: tuple[KbMaterial, ...],
    assistance_mode: AssistanceMode,
    max_chars_per_material: int,
    validated_code: ValidatedCode | None = None,
) -> list[BaseMessage]:
    sections = []
    for index, material in enumerate(materials, start=1):
        excerpt = material.content_text[:max_chars_per_material]
        sections.append(f"[{index}] ({_material_label(material)})\n{excerpt}")
    joined = "\n\n".join(sections)
    code_context = (
        f"\n\nCódigo validado del mensaje actual:\n{validated_code.text}"
        if validated_code is not None
        else ""
    )
    return [
        SystemMessage(
            content=_TUTOR_SYSTEM + _MODE_INSTRUCTIONS.get(assistance_mode, ""),
        ),
        HumanMessage(
            content=(
                f"Extractos de la base de conocimiento:\n{joined}\n\n"
                f"Mensaje del estudiante:\n{message}{code_context}"
            )
        ),
    ]


def _validated_topic(
    raw_topic: str | None,
    *,
    validated_code: ValidatedCode | None = None,
) -> str | None:
    """Keep only short, single-line, code-free topics; never trust the model."""
    if raw_topic is None:
        return None
    topic = raw_topic.strip()
    if not topic or len(topic) > MAX_TOPIC_CHARS:
        return None
    if "\n" in topic or "`" in topic or "def " in topic or ";" in topic:
        return None
    if validated_code is not None and _topic_echoes_code(
        topic=topic,
        code=validated_code.text,
    ):
        return None
    return topic


def _topic_echoes_code(*, topic: str, code: str) -> bool:
    """Reject code-shaped echoes while allowing ordinary conceptual vocabulary."""
    if topic.casefold() not in code.casefold():
        return False
    return not (
        _NATURAL_LANGUAGE_TOPIC.fullmatch(topic)
        and not any(character.isupper() for character in topic[1:])
    )


def _cited_materials(
    materials: tuple[KbMaterial, ...],
    used: tuple[int, ...],
) -> tuple[KbMaterial, ...]:
    if used:
        cited = tuple(materials[index - 1] for index in used if 1 <= index <= len(materials))
        if cited:
            return cited
    return materials


def _material_label(material: KbMaterial) -> str:
    return material.source_label or f"material {material.material_id}"


def _citation_line(materials: tuple[KbMaterial, ...]) -> str:
    cited = ", ".join(
        f"{_material_label(material)} (versión {material.source_version})" for material in materials
    )
    return f"Fuente: KB Store / {cited}"
