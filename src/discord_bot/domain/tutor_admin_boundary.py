"""Pure rules that keep A2 drafts free of administrative content."""

from __future__ import annotations

import re

_ADMIN_LEAK_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bparcial(?:es)?\b",
        r"\bexamen(?:es)?\b",
        r"\bfecha(?:s)?\b",
        r"\breglamento\b",
        r"\brecupera(?:torio|ci[oó]n)\b",
        r"\bmodalidad\b",
        r"\basistencia\b",
        r"\bevaluables?\s+activos?\b",
        r"\bconfig\s+store\b",
        # Mixed-turn leakage: A2 still sees the full student message and may
        # answer deadlines / "where to look" instead of leaving that to A3.
        r"\bcronograma\b",
        r"\baula\s+virtual\b",
        r"\bcu[aá]ndo\s+es\b",
        r"\banuncio(?:s)?\s+de\s+(?:la\s+)?c[aá]tedra\b",
        r"\b(?:dos|varias)\s+partes\b",
        r"\bplazo(?:s)?\b",
    )
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def body_leaks_administrative_content(body: str) -> bool:
    """True when a tutor draft mentions administrative dates/rules content."""
    return any(pattern.search(body) for pattern in _ADMIN_LEAK_PATTERNS)


def strip_administrative_leakage(body: str) -> str:
    """Drop sentences that leak admin topics; keep the pedagogical remainder."""
    parts = [part.strip() for part in _SENTENCE_SPLIT.split(body) if part.strip()]
    kept = [part for part in parts if not body_leaks_administrative_content(part)]
    return "\n\n".join(kept).strip()
