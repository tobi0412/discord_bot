"""A1 frontier coordinator — classify intent and decompose mixed messages."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, create_model

from discord_bot.domain.models import SubjectId
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.domain.turn import (
    ActiveSpecialist,
    SpecialistReply,
    SpecialistSubTask,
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

_A1_LLM_SYSTEM = (
    "Classify the student message with route_to_specialists. "
    "Use a2 (tutor), a3 (admin), a5 (feedback). Choose every applicable target. "
    "Use an empty targets list when the request is unsupported or too ambiguous."
)

_A1_SUBJECT_CHOICE_SYSTEM = (
    "Interpret the student's reply to a subject disambiguation prompt. "
    "Call choose_subject with exactly one candidate subject_id, or null when "
    "the reply does not identify one candidate."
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


@dataclass(frozen=True, slots=True)
class A1Decomposition:
    """Parallel specialist sub-tasks from one inbound message."""

    sub_tasks: tuple[SpecialistSubTask, ...]
    proposed_active_specialist: ActiveSpecialist

    def boundary_reply(self) -> SpecialistReply | None:
        return None

    def decomposition(
        self,
    ) -> tuple[tuple[SpecialistSubTask, ...], ActiveSpecialist] | None:
        return (self.sub_tasks, self.proposed_active_specialist)


@dataclass(frozen=True, slots=True)
class A1BoundaryReply:
    """Safe fallback when rules and LLM cannot classify."""

    reply: SpecialistReply

    def boundary_reply(self) -> SpecialistReply | None:
        return self.reply

    def decomposition(
        self,
    ) -> tuple[tuple[SpecialistSubTask, ...], ActiveSpecialist] | None:
        return None


A1Result = A1Decomposition | A1BoundaryReply


class RouteToSpecialists(BaseModel):
    """Select specialist targets without rewriting the student's message."""

    model_config = ConfigDict(title="route_to_specialists")

    targets: list[ActiveSpecialist]


class _ChooseSubject(BaseModel):
    """Dynamic base for the per-DM candidate enum."""

    subject_id: str | None


class A1Coordinator:
    """Classify intent and decompose mixed messages into specialist sub-tasks."""

    def __init__(self, chat_model: BaseChatModel) -> None:
        self._chat_model = chat_model

    async def route(self, *, message: str) -> A1Result:
        """Return sub-task descriptors or a boundary reply."""
        targets = self._detect_targets(message)
        if not targets:
            targets = await self._llm_targets(message)
        if not targets:
            return A1BoundaryReply(reply=_BOUNDARY_REPLY)
        return _decomposition(message, targets)

    def requires_handoff(self, *, active: ActiveSpecialist, message: str) -> bool:
        """True when the active specialist should defer to A1 for re-routing."""
        targets = self._detect_targets(message)
        if not targets:
            return False
        if len(targets) > 1:
            return True
        return active not in targets

    async def interpret_subject_choice(
        self,
        *,
        message: str,
        candidates: tuple[SubjectRegistration, ...],
    ) -> SubjectId | None:
        """Interpret a DM subject choice against a closed candidate list."""
        deterministic = _deterministic_subject_choice(message=message, candidates=candidates)
        if deterministic is not None:
            return deterministic
        return await self._llm_subject_choice(message=message, candidates=candidates)

    def _detect_targets(self, message: str) -> set[ActiveSpecialist]:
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

    async def _llm_targets(self, message: str) -> set[ActiveSpecialist]:
        routing = await structured_tool_call(
            model=self._chat_model,
            schema=RouteToSpecialists,
            messages=(
                SystemMessage(content=_A1_LLM_SYSTEM),
                HumanMessage(content=message),
            ),
        )
        return set(routing.targets) if routing is not None else set()

    async def _llm_subject_choice(
        self,
        *,
        message: str,
        candidates: tuple[SubjectRegistration, ...],
    ) -> SubjectId | None:
        schema = _subject_choice_schema(candidates)
        candidate_lines = "\n".join(
            f"- {candidate.subject_id}: {candidate.display_name}" for candidate in candidates
        )
        choice = await structured_tool_call(
            model=self._chat_model,
            schema=schema,
            messages=(
                SystemMessage(content=_A1_SUBJECT_CHOICE_SYSTEM),
                HumanMessage(
                    content=(
                        f"Student reply:\n{message}\n\n"
                        f"Eligible subject candidates:\n{candidate_lines}"
                    )
                ),
            ),
        )
        if choice is None or choice.subject_id is None:
            return None
        return SubjectId(choice.subject_id)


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


def _decomposition(message: str, targets: set[ActiveSpecialist]) -> A1Decomposition:
    ordered = _order_targets(targets)
    return A1Decomposition(
        sub_tasks=tuple(SpecialistSubTask(target=target, message=message) for target in ordered),
        proposed_active_specialist=ordered[0],
    )


def _order_targets(targets: set[ActiveSpecialist]) -> tuple[ActiveSpecialist, ...]:
    return tuple(target for target in _DOMINANCE_ORDER if target in targets)


def _deterministic_subject_choice(
    *,
    message: str,
    candidates: tuple[SubjectRegistration, ...],
) -> SubjectId | None:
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
