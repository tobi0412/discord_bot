"""Pure validation for A6 configuration proposals."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigStoreFieldValue,
)

_ELLIPSIS_SPLIT = re.compile(r"(?:\.\.\.|…|\(\.\.\.\)|\[\.\.\.\])")


@dataclass(frozen=True, slots=True)
class ConfigUpdateExtractionCandidate:
    """One schema-validated proposal before source-fragment validation."""

    field: ConfigStoreField
    value: ConfigStoreFieldValue
    source_fragment: str


def validate_config_update_candidates(
    *,
    candidates: tuple[ConfigUpdateExtractionCandidate, ...],
    source_text: str,
) -> tuple[ConfigUpdateExtractionCandidate, ...]:
    """Keep unique fields backed by a recoverable non-empty source substring."""
    validated: list[ConfigUpdateExtractionCandidate] = []
    seen: set[ConfigStoreField] = set()
    for candidate in candidates:
        if candidate.field in seen:
            continue
        resolved = resolve_source_fragment(
            fragment=candidate.source_fragment,
            source_text=source_text,
        )
        if resolved is None:
            continue
        seen.add(candidate.field)
        validated.append(replace(candidate, source_fragment=resolved))
    return tuple(validated)


def validate_operation_source_fragments(
    *,
    fragments: tuple[str, ...],
    source_text: str,
) -> tuple[str, ...]:
    """Return recoverable verbatim fragments; drop ops whose citation cannot be recovered."""
    resolved: list[str] = []
    for fragment in fragments:
        recovered = resolve_source_fragment(fragment=fragment, source_text=source_text)
        if recovered is None:
            continue
        resolved.append(recovered)
    return tuple(resolved)


def resolve_source_fragment(*, fragment: str, source_text: str) -> str | None:
    """Return a verbatim substring of ``source_text``, or ``None`` if unsupported.

    Exact matches win. Otherwise recover a contiguous source span when the LLM
    abbreviated with ``...`` / ``…``, or stitched non-adjacent cronograma lines
    without ellipsis — every usable anchor must appear in order in the source.
    """
    if not fragment:
        return None
    if fragment in source_text:
        return fragment
    recovered = _recover_ellipsis_fragment(fragment=fragment, source_text=source_text)
    if recovered is not None:
        return recovered
    return _recover_line_anchor_fragment(fragment=fragment, source_text=source_text)


def _recover_ellipsis_fragment(*, fragment: str, source_text: str) -> str | None:
    parts = [part.strip() for part in _ELLIPSIS_SPLIT.split(fragment) if part.strip()]
    return _span_covering_ordered_anchors(anchors=parts, source_text=source_text)


def _recover_line_anchor_fragment(*, fragment: str, source_text: str) -> str | None:
    """Recover when the model drops intervening lines but keeps real line anchors."""
    lines = [line.strip() for line in fragment.splitlines() if line.strip()]
    # Short tokens like "X" or bare numbers are too ambiguous as anchors.
    anchors = [line for line in lines if len(line) >= 8]
    return _span_covering_ordered_anchors(anchors=anchors, source_text=source_text)


def _span_covering_ordered_anchors(
    *,
    anchors: list[str],
    source_text: str,
) -> str | None:
    if len(anchors) < 2:
        return None

    search_from = 0
    span_start: int | None = None
    span_end: int | None = None
    for anchor in anchors:
        idx = source_text.find(anchor, search_from)
        if idx < 0:
            return None
        if span_start is None:
            span_start = idx
        span_end = idx + len(anchor)
        search_from = span_end
    if span_start is None or span_end is None:
        return None
    return source_text[span_start:span_end]
