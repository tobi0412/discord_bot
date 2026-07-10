"""A2 tutor agent — pedagogical answers grounded in KB Store."""

from __future__ import annotations

import json

from discord_bot.application.agent_prompt import AgentPrompt
from discord_bot.domain.models import (
    AssistanceMode,
    KbMaterial,
    SpecialistReply,
    SubjectId,
    VectorSearchCompleted,
)
from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingClient,
    TextEmbeddingsCreated,
)
from discord_bot.domain.ports.kb_store import KbStore
from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionUnavailable,
)
from discord_bot.domain.ports.vector_store import VectorStore

DEFAULT_MAX_MATERIALS = 5
DEFAULT_MAX_CHARS_PER_MATERIAL = 1500
MAX_TOPIC_CHARS = 80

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

_TUTOR_ROLE_PERSONA = (
    "Sos el tutor pedagógico de una materia universitaria. Respondé SOLO con la "
    "información de los extractos de la base de conocimiento provistos; no "
    "inventes fuentes ni contenido de la cátedra. "
)

_TUTOR_INSTRUCTION = (
    "Explicá conceptos, interpretá "
    "consignas sin oficializarlas, orientá sobre código y generá quizzes o "
    "checklists formativos. "
)

_TUTOR_GUARDRAILS: tuple[str, ...] = (
    "Nunca des una solución completa lista para entregar, "
    "nunca corrijas oficialmente ni asignes notas. ",
)

_TUTOR_OUTPUT_FORMAT = (
    'Respondé JSON: {"handoff": bool, "body": str, "used": [int], "topic": str|null}. '
    "handoff=true si el mensaje es administrativo (fechas, reglas, modalidad), "
    "feedback de la cursada, fuera del alcance de la materia o una situación de "
    "riesgo personal; en ese caso body vacío. used lista los números de extracto "
    "que usaste. topic es una frase corta con el tema que el estudiante está "
    "trabajando (sin código), o null."
)

_MODE_INSTRUCTIONS: dict[AssistanceMode, str] = {
    AssistanceMode.GUIDED_ONLY: (
        " MODO GUIADO: hay una evaluación activa. Limitate a diagnóstico y "
        "pistas; no des la implementación final ni una respuesta corregida "
        "completa."
    ),
    AssistanceMode.REFUSE_SOLUTION: (
        " MODO RESTRINGIDO: hay una evaluación activa estricta. Si piden una "
        "solución lista para entregar, rechazá brevemente y ofrecé como máximo "
        "UNA pista conceptual; no des pasos completos ni código final."
    ),
}


class A2TutorAgent:
    """Pedagogical specialist grounded in the subject's KB materials."""

    def __init__(
        self,
        *,
        kb_store: KbStore,
        llm_client: LLMClient,
        vector_store: VectorStore | None = None,
        embedding_client: TextEmbeddingClient | None = None,
        max_materials: int = DEFAULT_MAX_MATERIALS,
        max_chars_per_material: int = DEFAULT_MAX_CHARS_PER_MATERIAL,
    ) -> None:
        self._kb_store = kb_store
        self._llm_client = llm_client
        self._vector_store = vector_store
        self._embedding_client = embedding_client
        self._max_materials = max_materials
        self._max_chars_per_material = max_chars_per_material

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
    ) -> SpecialistReply:
        selected = await self._retrieve_materials(subject_id=subject_id, message=message)
        if selected is None:
            return SpecialistReply(body=RETRIEVAL_UNAVAILABLE_BODY, handoff_required=False)
        if not selected:
            return SpecialistReply(body=NO_MATERIAL_BODY, handoff_required=False)

        completion = await self._llm_client.complete(
            self._build_prompt(
                message=message,
                materials=selected,
                assistance_mode=assistance_mode,
            ).to_llm_request(logical_caller="a2.tutor_answer")
        )
        if isinstance(completion, LlmCompletionUnavailable):
            return SpecialistReply(body=UNAVAILABLE_BODY, handoff_required=False)

        handoff, body, used, topic = _parse_completion(completion.content)
        if handoff:
            return SpecialistReply(body="", handoff_required=True)
        if not body.strip():
            return SpecialistReply(body=UNAVAILABLE_BODY, handoff_required=False)
        cited = _cited_materials(selected, used)
        return SpecialistReply(
            body=f"{body.strip()}\n\n{_citation_line(cited)}",
            handoff_required=False,
            requested_assistance_mode=assistance_mode,
            proposed_memory_topic=topic,
        )

    def _build_prompt(
        self,
        *,
        message: str,
        materials: tuple[KbMaterial, ...],
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
    ) -> AgentPrompt:
        sections = []
        for index, material in enumerate(materials, start=1):
            excerpt = material.content_text[: self._max_chars_per_material]
            sections.append(f"[{index}] ({_material_label(material)})\n{excerpt}")
        joined = "\n\n".join(sections)
        return AgentPrompt(
            role_persona=_TUTOR_ROLE_PERSONA,
            instruction=_TUTOR_INSTRUCTION,
            constraints=_TUTOR_GUARDRAILS,
            output_format=_TUTOR_OUTPUT_FORMAT + _MODE_INSTRUCTIONS.get(assistance_mode, ""),
            context=(f"Extractos de la base de conocimiento:\n{joined}",),
            user_input=f"Mensaje del estudiante:\n{message}",
        )

    async def _retrieve_materials(
        self,
        *,
        subject_id: SubjectId,
        message: str,
    ) -> tuple[KbMaterial, ...] | None:
        if self._vector_store is None or self._embedding_client is None:
            return None

        query_embedding = await self._embedding_client.embed_texts(
            texts=(message,),
            logical_caller="a2.kb_query_embedding",
        )
        if not isinstance(query_embedding, TextEmbeddingsCreated):
            return None
        if len(query_embedding.embeddings) != 1:
            return None

        search = await self._vector_store.search(
            subject_id=subject_id,
            embedding=query_embedding.embeddings[0],
            limit=self._max_materials,
        )
        if not isinstance(search, VectorSearchCompleted):
            return None
        if not search.hits:
            return ()

        materials = await self._kb_store.list_materials(subject_id=subject_id)
        canonical = {
            (material.material_id, material.source_version): material for material in materials
        }
        selected: list[KbMaterial] = []
        seen = set()
        for hit in search.hits:
            if hit.subject_id != subject_id:
                continue
            key = (hit.material_id, hit.source_version)
            if key in seen:
                continue
            material = canonical.get(key)
            if material is None:
                continue
            selected.append(material)
            seen.add(key)
            if len(selected) >= self._max_materials:
                break
        return tuple(selected)


def _parse_completion(
    content: str,
) -> tuple[bool, str, tuple[int, ...] | None, str | None]:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        return (False, content, None, None)
    if not isinstance(payload, dict):
        return (False, content, None, None)
    handoff = payload.get("handoff") is True
    body = payload.get("body")
    used_raw = payload.get("used")
    used: tuple[int, ...] | None = None
    if isinstance(used_raw, list) and all(isinstance(item, int) for item in used_raw):
        used = tuple(used_raw)
    return (
        handoff,
        body if isinstance(body, str) else "",
        used,
        _validated_topic(payload.get("topic")),
    )


def _validated_topic(raw_topic: object) -> str | None:
    """Keep only short, single-line, code-free topics; never trust the model."""
    if not isinstance(raw_topic, str):
        return None
    topic = raw_topic.strip()
    if not topic or len(topic) > MAX_TOPIC_CHARS:
        return None
    if "\n" in topic or "`" in topic or "def " in topic or ";" in topic:
        return None
    return topic


def _cited_materials(
    materials: tuple[KbMaterial, ...],
    used: tuple[int, ...] | None,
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
