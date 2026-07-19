"""A1 graph nodes and deterministic routing helpers."""

from __future__ import annotations

import re
from typing import Any, Literal, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.runtime import Runtime
from pydantic import ConfigDict, create_model

from discord_bot.domain.models import SubjectId
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.domain.turn import (
    ActiveSpecialist,
    SpecialistReply,
    SpecialistSubTask,
)
from discord_bot.graph.agents.a1_coordinator.prompts import (
    A1_LLM_SYSTEM,
    A1_SUBJECT_CHOICE_SYSTEM,
)
from discord_bot.graph.agents.a1_coordinator.state import (
    A1BoundaryReply,
    A1Context,
    A1Decomposition,
    A1State,
    RouteToSpecialists,
    _ChooseSubject,
)
from discord_bot.graph.tool_calling import structured_tool_call

_BOUNDARY_REPLY = SpecialistReply(
    body=("No pude entender bien tu mensaje. Probá reformularlo o consultá a tu docente."),
    handoff_required=False,
)

_ADMIN_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bexamen\b",
        r"\bparcial\b",
        r"\bfecha\b",
        r"\bregla\b",
        r"\bmodalidad\b",
        r"\bcu[aá]ndo\b",
    )
)

_TUTOR_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bejercicio\b",
        r"\bteor[ií]a\b",
        r"\bc[oó]digo\b",
        r"\bpr[aá]ctica\b",
        r"\bayud",
    )
)

_FEEDBACK_PATTERN = re.compile(r"^/feedback\b", re.IGNORECASE)

_DOMINANCE_ORDER: tuple[ActiveSpecialist, ...] = (
    ActiveSpecialist.TUTOR,
    ActiveSpecialist.ADMIN,
    ActiveSpecialist.FEEDBACK,
)

_ORDINALS: dict[str, int] = {
    "primera": 1,
    "primer": 1,
    "uno": 1,
    "segunda": 2,
    "segundo": 2,
    "dos": 2,
    "tercera": 3,
    "tercero": 3,
    "tres": 3,
    "cuarta": 4,
    "cuarto": 4,
    "cuatro": 4,
    "quinta": 5,
    "quinto": 5,
    "cinco": 5,
}


def heuristic_hints(state: A1State) -> dict[str, Any]:
    """Collect deterministic specialist hints without invoking the model."""
    return {"heuristic_targets": _order_targets(detect_targets(state["message"]))}


async def classify_or_decompose(
    state: A1State,
    runtime: Runtime[A1Context],
) -> dict[str, Any]:
    """Keep heuristic targets or force one structured model classification."""
    targets = state.get("heuristic_targets", ())
    if not targets:
        routing = await structured_tool_call(
            model=runtime.context.chat_model,
            schema=RouteToSpecialists,
            messages=(
                SystemMessage(content=A1_LLM_SYSTEM),
                HumanMessage(content=state["message"]),
            ),
        )
        targets = _order_targets(set(routing.targets)) if routing is not None else ()
    return {"targets": targets}


def boundary_or_route(state: A1State) -> dict[str, Any]:
    """Emit either the explicit boundary reply or an ordered decomposition."""
    targets = state.get("targets", ())
    if not targets:
        return {"result": A1BoundaryReply(reply=_BOUNDARY_REPLY)}
    return {"result": _decomposition(state["message"], targets)}


def detect_targets(message: str) -> set[ActiveSpecialist]:
    """Return deterministic routing hints found in the inbound message."""
    targets: set[ActiveSpecialist] = set()
    if _FEEDBACK_PATTERN.search(message):
        targets.add(ActiveSpecialist.FEEDBACK)
    for patterns, specialist in (
        (_ADMIN_PATTERNS, ActiveSpecialist.ADMIN),
        (_TUTOR_PATTERNS, ActiveSpecialist.TUTOR),
    ):
        if any(pattern.search(message) for pattern in patterns):
            targets.add(specialist)
    return targets


async def llm_subject_choice(
    *,
    chat_model: BaseChatModel,
    message: str,
    candidates: tuple[SubjectRegistration, ...],
) -> SubjectId | None:
    """Interpret a subject choice through a candidate-constrained schema."""
    schema = _subject_choice_schema(candidates)
    candidate_lines = "\n".join(
        f"- {candidate.subject_id}: {candidate.display_name}" for candidate in candidates
    )
    choice = await structured_tool_call(
        model=chat_model,
        schema=schema,
        messages=(
            SystemMessage(content=A1_SUBJECT_CHOICE_SYSTEM),
            HumanMessage(
                content=(
                    f"Student reply:\n{message}\n\nEligible subject candidates:\n{candidate_lines}"
                )
            ),
        ),
    )
    if choice is None or choice.subject_id is None:
        return None
    return SubjectId(choice.subject_id)


def deterministic_subject_choice(
    *,
    message: str,
    candidates: tuple[SubjectRegistration, ...],
) -> SubjectId | None:
    """Resolve numeric, ordinal, identifier, and display-name choices."""
    normalized_message = _normalize(message)
    numeric = _numeric_choice(normalized_message)
    if numeric is not None:
        index = numeric - 1
        if 0 <= index < len(candidates):
            return candidates[index].subject_id
        return None

    matches = [
        candidate.subject_id
        for candidate in candidates
        if _candidate_matches(normalized_message, candidate)
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _subject_choice_schema(
    candidates: tuple[SubjectRegistration, ...],
) -> type[_ChooseSubject]:
    allowed = tuple(str(candidate.subject_id) for candidate in candidates)
    subject_literal = Literal[*allowed]  # type: ignore[valid-type]
    nullable_subject_literal = subject_literal | None
    schema = create_model(
        "ChooseSubject",
        __base__=_ChooseSubject,
        __config__=ConfigDict(title="choose_subject"),
        subject_id=(nullable_subject_literal, ...),
    )
    return cast(type[_ChooseSubject], schema)


def _decomposition(
    message: str,
    targets: tuple[ActiveSpecialist, ...],
) -> A1Decomposition:
    return A1Decomposition(
        sub_tasks=tuple(SpecialistSubTask(target=target, message=message) for target in targets),
        proposed_active_specialist=targets[0],
    )


def _order_targets(
    targets: set[ActiveSpecialist],
) -> tuple[ActiveSpecialist, ...]:
    return tuple(target for target in _DOMINANCE_ORDER if target in targets)


def _numeric_choice(normalized_message: str) -> int | None:
    if normalized_message.isdecimal():
        return int(normalized_message)
    if normalized_message in _ORDINALS:
        return _ORDINALS[normalized_message]
    ordinal_matches = {
        value for token, value in _ORDINALS.items() if token in normalized_message.split()
    }
    if len(ordinal_matches) == 1:
        return ordinal_matches.pop()
    return None


def _candidate_matches(normalized_message: str, candidate: SubjectRegistration) -> bool:
    subject_id = _normalize(str(candidate.subject_id))
    display_name = _normalize(str(candidate.display_name))
    display_tokens = {token for token in display_name.split() if len(token) >= 4}
    return (
        subject_id in normalized_message
        or display_name in normalized_message
        or any(token in normalized_message for token in display_tokens)
    )


def _normalize(value: str) -> str:
    return " ".join(value.casefold().strip().split())
