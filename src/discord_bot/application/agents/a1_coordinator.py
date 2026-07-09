"""A1 frontier coordinator — classify intent and decompose mixed messages."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from discord_bot.domain.models import (
    ActiveSpecialist,
    SpecialistReply,
    SpecialistSubTask,
    SubjectId,
    SubjectRegistration,
)
from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionUnavailable,
)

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

_TARGET_ALIASES: dict[str, ActiveSpecialist] = {
    "a2": ActiveSpecialist.TUTOR,
    "a3": ActiveSpecialist.ADMIN,
    "a5": ActiveSpecialist.FEEDBACK,
}

_A1_LLM_SYSTEM = (
    "Classify the student message into specialist targets. "
    'Reply with JSON only: {"targets": ["a2"]} using a2 (tutor), a3 (admin), a5 (feedback).'
)

_A1_SUBJECT_CHOICE_SYSTEM = (
    "Interpret the student's reply to a subject disambiguation prompt. "
    "Choose only one subject_id from the provided candidates. "
    'Reply with JSON only: {"subject_id": "candidate-id"} or {"subject_id": null}.'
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


@dataclass(frozen=True, slots=True)
class A1BoundaryReply:
    """Safe fallback when rules and LLM cannot classify."""

    reply: SpecialistReply


A1Result = A1Decomposition | A1BoundaryReply


class A1Coordinator:
    """Classify intent and decompose mixed messages into specialist sub-tasks."""

    def __init__(self, llm_client: LLMClient) -> None:
        self._llm_client = llm_client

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
        result = await self._llm_client.complete(
            LlmCompletionRequest(
                prompt=message,
                system=_A1_LLM_SYSTEM,
                logical_caller="a1.route_targets",
            ),
        )
        if isinstance(result, LlmCompletionUnavailable):
            return set()

        try:
            payload = json.loads(result.content)
        except json.JSONDecodeError:
            return set()

        raw_targets = payload.get("targets")
        if not isinstance(raw_targets, list):
            return set()

        targets: set[ActiveSpecialist] = set()
        for item in raw_targets:
            if isinstance(item, str) and item in _TARGET_ALIASES:
                targets.add(_TARGET_ALIASES[item])
        return targets

    async def _llm_subject_choice(
        self,
        *,
        message: str,
        candidates: tuple[SubjectRegistration, ...],
    ) -> SubjectId | None:
        candidate_ids = {candidate.subject_id for candidate in candidates}
        prompt = json.dumps(
            {
                "student_reply": message,
                "candidates": [
                    {
                        "subject_id": str(candidate.subject_id),
                        "display_name": str(candidate.display_name),
                    }
                    for candidate in candidates
                ],
            },
            ensure_ascii=False,
        )
        result = await self._llm_client.complete(
            LlmCompletionRequest(
                prompt=prompt,
                system=_A1_SUBJECT_CHOICE_SYSTEM,
                logical_caller="a1.subject_choice",
            ),
        )
        if isinstance(result, LlmCompletionUnavailable):
            return None

        try:
            payload = json.loads(result.content)
        except json.JSONDecodeError:
            return None

        raw_subject_id = payload.get("subject_id")
        if not isinstance(raw_subject_id, str):
            return None
        subject_id = SubjectId(raw_subject_id)
        if subject_id not in candidate_ids:
            return None
        return subject_id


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
