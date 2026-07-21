"""Node callables and deterministic helpers for A2's graph."""

from __future__ import annotations

import re
from typing import Any, Literal

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.messages.tool import ToolCall
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.runtime import Runtime

from discord_bot.domain.assistance_mode_rules import draft_violates_assistance_mode
from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.models import AssistanceMode
from discord_bot.domain.turn import SpecialistReply, ValidatedCode
from discord_bot.domain.tutor_admin_boundary import (
    body_leaks_administrative_content,
    strip_administrative_leakage,
)
from discord_bot.graph.agents.a2_tutor.prompts import (
    _ANSWER_SYSTEM,
    _MODE_INSTRUCTIONS,
    _REACT_SYSTEM,
    _REVISE_SYSTEM,
    NO_MATERIAL_BODY,
    RETRIEVAL_UNAVAILABLE_BODY,
    UNAVAILABLE_BODY,
    UNGROUNDED_BODY,
)
from discord_bot.graph.agents.a2_tutor.state import (
    MAX_SEARCH_ROUNDS,
    A2Context,
    A2State,
    CritiqueResult,
    TutorAnswerArguments,
    _SearchCompleted,
    _SearchUnavailable,
)
from discord_bot.graph.agents.a2_tutor.tools import SearchKbArguments, search_kb
from discord_bot.graph.langsmith_observability import (
    ObservabilityOutcome,
    attach_run_metadata,
)
from discord_bot.graph.tool_calling import invoke_tool_model, structured_tool_call

MAX_TOPIC_CHARS = 80
_NATURAL_LANGUAGE_TOPIC = re.compile(r"^[^\W\d_]+(?:\s+[^\W\d_]+)*$", re.UNICODE)
_TUTOR_ANSWER_TOOL_NAME = convert_to_openai_tool(TutorAnswerArguments)["function"]["name"]
_A2_REACT_TOOLS: tuple[Any, ...] = (search_kb, TutorAnswerArguments)

RouteAfterModel = Literal["tools", "critique", "answer", "finalize"]
RouteAfterCollect = Literal["model", "answer", "finalize"]
RouteAfterCritique = Literal["revise", "finalize"]


async def model_node(state: A2State, runtime: Runtime[A2Context]) -> dict[str, Any]:
    """One bounded ReAct turn: search_kb and/or structured tutor_answer."""
    search_count = state.get("search_count", 0)
    remaining = MAX_SEARCH_ROUNDS - search_count
    assistance_mode = state.get("assistance_mode", AssistanceMode.NORMAL)
    messages = _react_messages(
        state=state,
        assistance_mode=assistance_mode,
        validated_code=runtime.context.validated_code,
        max_chars_per_material=runtime.context.max_chars_per_material,
        remaining_searches=remaining,
    )

    if remaining <= 0:
        return {}

    response = await invoke_tool_model(
        model=runtime.context.chat_model,
        tools=_A2_REACT_TOOLS,
        tool_choice="required" if search_count == 0 else "auto",
        messages=messages,
    )
    if response is None:
        return {"messages": [AIMessage(content="")]}

    search_calls, draft = _bounded_react_calls(
        response.tool_calls,
        remaining_searches=remaining,
    )
    updates: dict[str, Any] = {
        "messages": [AIMessage(content=response.content, tool_calls=search_calls)],
    }
    if draft is not None:
        updates["draft"] = draft
    return updates


def route_after_model(state: A2State) -> RouteAfterModel:
    """Execute search tools, critique a draft, force an answer, or fail closed."""
    if state.get("draft") is not None:
        return "critique"
    last = state.get("messages", [])[-1] if state.get("messages") else None
    if isinstance(last, AIMessage) and last.tool_calls:
        return "tools"
    if state.get("materials"):
        return "answer"
    return "finalize"


async def collect_tool_results(state: A2State) -> dict[str, Any]:
    """Merge ToolNode search artifacts into the accumulated retrieved set."""
    tool_messages: list[ToolMessage] = []
    for message in reversed(state.get("messages", [])):
        if isinstance(message, AIMessage):
            break
        if isinstance(message, ToolMessage):
            tool_messages.append(message)
    tool_messages.reverse()

    materials = list(state.get("materials", ()))
    seen = {(material.material_id, material.source_version) for material in materials}
    search_count = state.get("search_count", 0)
    retrieval_unavailable = state.get("retrieval_unavailable", False)
    executed = 0

    for message in tool_messages:
        artifact = message.artifact
        if isinstance(artifact, _SearchUnavailable):
            retrieval_unavailable = True
            executed += 1
            continue
        if not isinstance(artifact, _SearchCompleted):
            retrieval_unavailable = True
            executed += 1
            continue
        executed += 1
        for material in artifact.materials:
            key = (material.material_id, material.source_version)
            if key in seen:
                continue
            materials.append(material)
            seen.add(key)

    return {
        "materials": tuple(materials),
        "search_count": search_count + executed,
        "retrieval_unavailable": retrieval_unavailable,
    }


def route_after_collect(state: A2State) -> RouteAfterCollect:
    """Continue ReAct, force an answer at the cap, or stop on hard retrieval failure."""
    materials = state.get("materials", ())
    if state.get("retrieval_unavailable") and not materials:
        return "finalize"
    if state.get("search_count", 0) >= MAX_SEARCH_ROUNDS:
        return "answer"
    return "model"


async def answer_node(state: A2State, runtime: Runtime[A2Context]) -> dict[str, Any]:
    """Force one structured answer once retrieval is done or capped."""
    if state.get("draft") is not None:
        return {}
    materials = state.get("materials", ())
    if not materials:
        return {}

    assistance_mode = state.get("assistance_mode", AssistanceMode.NORMAL)
    parsed = await structured_tool_call(
        model=runtime.context.chat_model,
        schema=TutorAnswerArguments,
        messages=_answer_messages(
            message=state["message"],
            materials=materials,
            assistance_mode=assistance_mode,
            max_chars_per_material=runtime.context.max_chars_per_material,
            validated_code=runtime.context.validated_code,
        ),
    )
    return {"draft": parsed}


def critique_node(state: A2State) -> dict[str, CritiqueResult]:
    """Deterministic citation + assistance-mode critique (at most one revise follows)."""
    draft = state.get("draft")
    if draft is None:
        attach_run_metadata(
            agent_id="a2",
            critique_passed=False,
            outcome=ObservabilityOutcome.UNAVAILABLE,
        )
        return {"critique": CritiqueResult(passed=False, reason="missing draft")}
    if draft.handoff:
        attach_run_metadata(
            agent_id="a2",
            critique_passed=True,
            outcome=ObservabilityOutcome.SKIPPED,
        )
        return {"critique": CritiqueResult(passed=True)}

    materials = state.get("materials", ())
    assistance_mode = state.get("assistance_mode", AssistanceMode.NORMAL)
    if not draft.body.strip():
        attach_run_metadata(
            agent_id="a2",
            critique_passed=False,
            outcome=ObservabilityOutcome.UNAVAILABLE,
        )
        return {"critique": CritiqueResult(passed=False, reason="empty body")}
    used = tuple(draft.used)
    if not _citations_subset_of_retrieved(used=used, material_count=len(materials)):
        attach_run_metadata(
            agent_id="a2",
            critique_passed=False,
            citation_count=0,
            outcome=ObservabilityOutcome.UNAVAILABLE,
        )
        return {
            "critique": CritiqueResult(
                passed=False,
                reason="cited materials must be a subset of the retrieved set",
            )
        }
    if _requires_grounding_citation(
        materials=materials,
        used=used,
        assistance_mode=assistance_mode,
    ):
        attach_run_metadata(
            agent_id="a2",
            critique_passed=False,
            citation_count=0,
            outcome=ObservabilityOutcome.UNAVAILABLE,
        )
        return {
            "critique": CritiqueResult(
                passed=False,
                reason="must cite at least one retrieved extract when material is available",
            )
        }
    if draft_violates_assistance_mode(body=draft.body, assistance_mode=assistance_mode):
        attach_run_metadata(
            agent_id="a2",
            critique_passed=False,
            citation_count=len(_cited_materials(materials, used)),
            outcome=ObservabilityOutcome.BLOCKED,
        )
        return {
            "critique": CritiqueResult(
                passed=False,
                reason="draft violates the active assistance_mode constraints",
            )
        }
    if body_leaks_administrative_content(draft.body):
        attach_run_metadata(
            agent_id="a2",
            critique_passed=False,
            citation_count=len(_cited_materials(materials, used)),
            outcome=ObservabilityOutcome.BLOCKED,
        )
        return {
            "critique": CritiqueResult(
                passed=False,
                reason=(
                    "draft leaks administrative dates/rules; keep only the pedagogical explanation"
                ),
            )
        }
    attach_run_metadata(
        agent_id="a2",
        critique_passed=True,
        citation_count=len(_cited_materials(materials, used)),
        outcome=ObservabilityOutcome.OK,
    )
    return {"critique": CritiqueResult(passed=True)}


def route_after_critique(state: A2State) -> RouteAfterCritique:
    """Revise once on critique failure; never loop reflection."""
    critique = state.get("critique")
    if (
        critique is not None
        and not critique.passed
        and not state.get("revise_used", False)
        and state.get("materials")
    ):
        return "revise"
    return "finalize"


async def revise_node(state: A2State, runtime: Runtime[A2Context]) -> dict[str, Any]:
    """One revise pass driven by the critique reason; no second reflection."""
    draft = state.get("draft")
    critique = state.get("critique")
    materials = state.get("materials", ())
    if draft is None or critique is None or not materials:
        return {"revise_used": True}

    assistance_mode = state.get("assistance_mode", AssistanceMode.NORMAL)
    parsed = await structured_tool_call(
        model=runtime.context.chat_model,
        schema=TutorAnswerArguments,
        messages=_revise_messages(
            message=state["message"],
            materials=materials,
            draft=draft,
            critique_reason=critique.reason or "revise the draft",
            assistance_mode=assistance_mode,
            max_chars_per_material=runtime.context.max_chars_per_material,
            validated_code=runtime.context.validated_code,
        ),
    )
    updates: dict[str, Any] = {"revise_used": True}
    if parsed is not None:
        updates["draft"] = parsed
    return updates


def finalize_node(state: A2State, runtime: Runtime[A2Context]) -> dict[str, SpecialistReply]:
    """Build the specialist candidate reply; policy/dispatcher stay outside."""
    materials = state.get("materials", ())
    if state.get("retrieval_unavailable") and not materials:
        attach_run_metadata(
            agent_id="a2",
            citation_count=0,
            outcome=ObservabilityOutcome.UNAVAILABLE,
        )
        return {
            "reply": SpecialistReply(
                body=RETRIEVAL_UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }

    draft = state.get("draft")
    if draft is not None and draft.handoff:
        attach_run_metadata(
            agent_id="a2",
            citation_count=0,
            outcome=ObservabilityOutcome.SKIPPED,
        )
        return {"reply": SpecialistReply(body="", handoff_required=True)}

    if draft is not None and draft.body.strip():
        reply = _specialist_reply_from_draft(
            draft=draft,
            materials=materials,
            assistance_mode=state.get("assistance_mode", AssistanceMode.NORMAL),
            validated_code=runtime.context.validated_code,
        )
        cited = _cited_materials(materials, tuple(draft.used))
        attach_run_metadata(
            agent_id="a2",
            citation_count=len(cited),
            outcome=(
                ObservabilityOutcome.UNAVAILABLE
                if reply.body == UNGROUNDED_BODY
                else ObservabilityOutcome.OK
            ),
        )
        return {"reply": reply}

    if not materials:
        if state.get("search_count", 0) > 0:
            attach_run_metadata(
                agent_id="a2",
                citation_count=0,
                outcome=ObservabilityOutcome.UNAVAILABLE,
            )
            return {
                "reply": SpecialistReply(
                    body=NO_MATERIAL_BODY,
                    handoff_required=False,
                )
            }
        attach_run_metadata(
            agent_id="a2",
            citation_count=0,
            outcome=ObservabilityOutcome.UNAVAILABLE,
        )
        return {
            "reply": SpecialistReply(
                body=UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }

    attach_run_metadata(
        agent_id="a2",
        citation_count=0,
        outcome=ObservabilityOutcome.UNAVAILABLE,
    )
    return {
        "reply": SpecialistReply(
            body=UNAVAILABLE_BODY,
            handoff_required=False,
        )
    }


def _specialist_reply_from_draft(
    *,
    draft: TutorAnswerArguments,
    materials: tuple[KbMaterial, ...],
    assistance_mode: AssistanceMode,
    validated_code: ValidatedCode | None,
) -> SpecialistReply:
    cited = _cited_materials(materials, tuple(draft.used))
    body = strip_administrative_leakage(draft.body.strip())
    if not body:
        return SpecialistReply(body=UNAVAILABLE_BODY, handoff_required=False)
    if _requires_grounding_citation(
        materials=materials,
        used=tuple(draft.used),
        assistance_mode=assistance_mode,
    ):
        # Critique should have caught this; fail closed if revise still left used empty.
        return SpecialistReply(body=UNGROUNDED_BODY, handoff_required=False)
    if cited:
        body = f"{body}\n\n{_citation_line(cited)}"
    return SpecialistReply(
        body=body,
        handoff_required=False,
        requested_assistance_mode=assistance_mode,
        proposed_memory_topic=_validated_topic(
            draft.topic,
            validated_code=validated_code,
        ),
    )


def _bounded_react_calls(
    calls: list[ToolCall],
    *,
    remaining_searches: int,
) -> tuple[list[ToolCall], TutorAnswerArguments | None]:
    search_calls: list[ToolCall] = []
    draft: TutorAnswerArguments | None = None
    searches_left = remaining_searches
    for call in calls:
        name = call["name"]
        if name == "search_kb":
            if searches_left <= 0 or draft is not None:
                continue
            try:
                SearchKbArguments.model_validate(call["args"])
            except ValueError:
                continue
            search_calls.append(call)
            searches_left -= 1
        elif name == _TUTOR_ANSWER_TOOL_NAME:
            if draft is not None:
                continue
            try:
                draft = TutorAnswerArguments.model_validate(call["args"])
            except ValueError:
                continue
    return search_calls, draft


def _react_messages(
    *,
    state: A2State,
    assistance_mode: AssistanceMode,
    validated_code: ValidatedCode | None,
    max_chars_per_material: int,
    remaining_searches: int,
) -> list[BaseMessage]:
    materials = state.get("materials", ())
    catalog = _material_catalog(materials, max_chars_per_material=max_chars_per_material)
    # Keep current-message code out of the first retrieval turn so it cannot shape
    # the embedding query; expose it on later ReAct turns once materials exist.
    include_code = bool(materials) or state.get("search_count", 0) > 0
    code_context = _code_context(validated_code) if include_code else ""
    history = [
        message
        for message in state.get("messages", [])
        if isinstance(message, (AIMessage, ToolMessage))
    ]
    return [
        SystemMessage(content=_REACT_SYSTEM + _MODE_INSTRUCTIONS.get(assistance_mode, "")),
        HumanMessage(
            content=(
                f"Búsquedas restantes: {remaining_searches}.\n\n"
                f"Extractos recuperados hasta ahora:\n{catalog}\n\n"
                f"Mensaje del estudiante:\n{state['message']}{code_context}"
            )
        ),
        *history,
    ]


def _answer_messages(
    *,
    message: str,
    materials: tuple[KbMaterial, ...],
    assistance_mode: AssistanceMode,
    max_chars_per_material: int,
    validated_code: ValidatedCode | None = None,
) -> list[BaseMessage]:
    catalog = _material_catalog(materials, max_chars_per_material=max_chars_per_material)
    code_context = _code_context(validated_code)
    return [
        SystemMessage(
            content=_ANSWER_SYSTEM + _MODE_INSTRUCTIONS.get(assistance_mode, ""),
        ),
        HumanMessage(
            content=(
                f"Extractos de la base de conocimiento:\n{catalog}\n\n"
                f"Mensaje del estudiante:\n{message}{code_context}"
            )
        ),
    ]


def _revise_messages(
    *,
    message: str,
    materials: tuple[KbMaterial, ...],
    draft: TutorAnswerArguments,
    critique_reason: str,
    assistance_mode: AssistanceMode,
    max_chars_per_material: int,
    validated_code: ValidatedCode | None,
) -> list[BaseMessage]:
    catalog = _material_catalog(materials, max_chars_per_material=max_chars_per_material)
    code_context = _code_context(validated_code)
    return [
        SystemMessage(content=_REVISE_SYSTEM + _MODE_INSTRUCTIONS.get(assistance_mode, "")),
        HumanMessage(
            content=(
                f"Extractos de la base de conocimiento:\n{catalog}\n\n"
                f"Mensaje del estudiante:\n{message}{code_context}\n\n"
                f"Borrador previo:\n"
                f"body={draft.body!r}\nhandoff={draft.handoff}\n"
                f"used={draft.used}\ntopic={draft.topic!r}\n\n"
                f"Crítica a corregir: {critique_reason}"
            )
        ),
    ]


def _material_catalog(
    materials: tuple[KbMaterial, ...],
    *,
    max_chars_per_material: int,
) -> str:
    if not materials:
        return "(ninguno)"
    sections: list[str] = []
    for index, material in enumerate(materials, start=1):
        excerpt = material.content_text[:max_chars_per_material]
        sections.append(f"[{index}] ({_material_label(material)})\n{excerpt}")
    return "\n\n".join(sections)


def _code_context(validated_code: ValidatedCode | None) -> str:
    if validated_code is None:
        return ""
    return f"\n\nCódigo validado del mensaje actual:\n{validated_code.text}"


def _citations_subset_of_retrieved(*, used: tuple[int, ...], material_count: int) -> bool:
    if not used:
        return True
    return all(1 <= index <= material_count for index in used)


def _requires_grounding_citation(
    *,
    materials: tuple[KbMaterial, ...],
    used: tuple[int, ...],
    assistance_mode: AssistanceMode,
) -> bool:
    """True when retrieved material exists but the draft cites none of it.

    ``REFUSE_SOLUTION`` may answer without KB footnotes (brief refusal + one hint).
    Handoffs never reach this check. Empty ``used`` with no materials is fine.
    """
    if not materials:
        return False
    if assistance_mode is AssistanceMode.REFUSE_SOLUTION:
        return False
    return not _cited_materials(materials, used)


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
    """Return only explicitly cited extracts — never fall back to citing all retrieved."""
    if not used:
        return ()
    return tuple(materials[index - 1] for index in used if 1 <= index <= len(materials))


def _material_label(material: KbMaterial) -> str:
    return material.source_label or f"material {material.material_id}"


def _citation_line(materials: tuple[KbMaterial, ...]) -> str:
    cited = ", ".join(
        f"{_material_label(material)} (versión {material.source_version})" for material in materials
    )
    return f"Fuente: KB Store / {cited}"
