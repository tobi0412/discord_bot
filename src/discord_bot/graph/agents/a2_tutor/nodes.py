"""Node callables and deterministic helpers for A2's graph."""

from __future__ import annotations

import re

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime, get_runtime

from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.models import AssistanceMode
from discord_bot.domain.turn import SpecialistReply, ValidatedCode
from discord_bot.graph.agents.a2_tutor.prompts import (
    _MODE_INSTRUCTIONS,
    _SEARCH_SYSTEM,
    _TUTOR_SYSTEM,
    NO_MATERIAL_BODY,
    RETRIEVAL_UNAVAILABLE_BODY,
    UNAVAILABLE_BODY,
)
from discord_bot.graph.agents.a2_tutor.state import (
    A2Context,
    A2State,
    TutorAnswerArguments,
    _SearchCompleted,
    _SearchOutcome,
    _SearchToolState,
    _SearchUnavailable,
)
from discord_bot.graph.agents.a2_tutor.tools import SearchKbArguments, search_kb
from discord_bot.graph.tool_calling import (
    invoke_tool_model,
    structured_tool_call,
    validated_tool_arguments,
)

MAX_TOPIC_CHARS = 80
_NATURAL_LANGUAGE_TOPIC = re.compile(r"^[^\W\d_]+(?:\s+[^\W\d_]+)*$", re.UNICODE)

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

    parsed = await structured_tool_call(
        model=runtime.context.chat_model,
        schema=TutorAnswerArguments,
        messages=_answer_messages(
            message=state["message"],
            materials=outcome.materials,
            assistance_mode=assistance_mode,
            max_chars_per_material=runtime.context.max_chars_per_material,
            validated_code=runtime.context.validated_code,
        ),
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
