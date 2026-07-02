"""A1 frontier coordinator — classify intent and decompose mixed messages."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from discord_bot.domain.models import ActiveSpecialist, SpecialistReply, SpecialistSubTask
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
            LlmCompletionRequest(prompt=message, system=_A1_LLM_SYSTEM),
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


def _decomposition(message: str, targets: set[ActiveSpecialist]) -> A1Decomposition:
    ordered = _order_targets(targets)
    return A1Decomposition(
        sub_tasks=tuple(SpecialistSubTask(target=target, message=message) for target in ordered),
        proposed_active_specialist=ordered[0],
    )


def _order_targets(targets: set[ActiveSpecialist]) -> tuple[ActiveSpecialist, ...]:
    return tuple(target for target in _DOMINANCE_ORDER if target in targets)
