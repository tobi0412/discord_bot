"""Pure rules for assistance-mode floors and pedagogical draft checks."""

from __future__ import annotations

import re

from discord_bot.domain.models import AssistanceMode

_ASSISTANCE_MODE_ORDER: tuple[AssistanceMode, ...] = (
    AssistanceMode.NORMAL,
    AssistanceMode.GUIDED_ONLY,
    AssistanceMode.REFUSE_SOLUTION,
)

_SOLUTION_REQUEST_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"dame la soluci[oó]n",
        r"soluci[oó]n completa",
        r"c[oó]digo completo",
        r"pas[aá]me la soluci[oó]n",
        r"respuesta final",
    )
)

_COMPLETE_SOLUTION_DRAFT_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE | re.MULTILINE)
    for pattern in (
        r"\b(?:ac[aá]|aqu[ií])\s+est[aá]\s+la\s+soluci[oó]n completa\b",
        r"\bte\s+(?:paso|dejo)\s+la\s+soluci[oó]n completa\b",
        r"\brespuesta final\s*:",
        r"\bc[oó]digo (?:final|completo)\s*:",
    )
)


def max_assistance_mode(*modes: AssistanceMode) -> AssistanceMode:
    """Return the strictest assistance mode among the given modes."""
    return max(modes, key=_ASSISTANCE_MODE_ORDER.index)


def solution_request_bump(body: str) -> AssistanceMode:
    """Raise to REFUSE_SOLUTION when the inbound text asks for a complete solution."""
    if any(pattern.search(body) for pattern in _SOLUTION_REQUEST_PATTERNS):
        return AssistanceMode.REFUSE_SOLUTION
    return AssistanceMode.NORMAL


def draft_violates_assistance_mode(*, body: str, assistance_mode: AssistanceMode) -> bool:
    """Return whether a specialist draft exceeds the resolved assistance mode."""
    if assistance_mode is AssistanceMode.NORMAL:
        return False
    return any(pattern.search(body) for pattern in _COMPLETE_SOLUTION_DRAFT_PATTERNS)
