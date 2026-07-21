"""Pure merge helpers for Config Store ``dates`` / ``rules`` text fields."""

from __future__ import annotations

import re
from enum import StrEnum

_LINE_SPLIT = re.compile(r"\r\n|\r|\n")
_NAMED_LINE = re.compile(
    r"^\s*(?P<name>[^:=\n]+?)\s*(?::|=)\s*(?P<value>.+?)\s*$",
    re.UNICODE,
)
_REPLACE_DATES = re.compile(
    r"(?i)\b(?:"
    r"reemplazar\s+(?:las\s+)?fechas|"
    r"nuevo\s+cronograma|"
    r"reemplazar\s+(?:el\s+)?cronograma"
    r")\b",
)
_REPLACE_RULES = re.compile(
    r"(?i)\b(?:"
    r"reemplazar\s+(?:las\s+)?reglas|"
    r"nuevo\s+reglamento|"
    r"reemplazar\s+(?:el\s+)?reglamento"
    r")\b",
)


class ExplicitReplaceTarget(StrEnum):
    DATES = "dates"
    RULES = "rules"


def detect_explicit_replace_signal(text: str) -> bool:
    """True when the teacher asks to replace dates and/or rules wholesale."""

    return bool(detect_explicit_replace_targets(text))


def detect_explicit_replace_targets(text: str) -> frozenset[ExplicitReplaceTarget]:
    """Which Config text fields the teacher asked to replace wholesale."""

    targets: set[ExplicitReplaceTarget] = set()
    if _REPLACE_DATES.search(text):
        targets.add(ExplicitReplaceTarget.DATES)
    if _REPLACE_RULES.search(text):
        targets.add(ExplicitReplaceTarget.RULES)
    return frozenset(targets)


def merge_named_lines(*, published: str | None, incoming: str, replace: bool = False) -> str:
    """Merge named ``Name: value`` lines; unmatched incoming lines append.

    When ``replace`` is true, return the normalized incoming block only.
    Empty published behaves like a fresh write of the incoming lines.
    """

    incoming_lines = _nonempty_lines(incoming)
    if replace or not (published or "").strip():
        return "\n".join(incoming_lines) if incoming_lines else incoming.strip()

    published_entries = _parse_named_block(published or "")
    by_key = {key: raw for key, raw in published_entries}
    order = [key for key, _ in published_entries]
    orphan_published = [
        line for line in _nonempty_lines(published or "") if _NAMED_LINE.match(line) is None
    ]

    for line in incoming_lines:
        match = _NAMED_LINE.match(line)
        if match is None:
            orphan_published.append(line)
            continue
        name = match.group("name").strip()
        value = match.group("value").strip()
        key = _normalize_key(name)
        if key not in by_key:
            order.append(key)
        by_key[key] = f"{name}: {value}"

    merged = [by_key[key] for key in order if key in by_key]
    merged.extend(orphan_published)
    return "\n".join(merged)


def _nonempty_lines(text: str) -> list[str]:
    return [line.strip() for line in _LINE_SPLIT.split(text) if line.strip()]


def _parse_named_block(text: str) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for line in _nonempty_lines(text):
        match = _NAMED_LINE.match(line)
        if match is None:
            continue
        name = match.group("name").strip()
        value = match.group("value").strip()
        entries.append((_normalize_key(name), f"{name}: {value}"))
    return entries


def _normalize_key(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().casefold())
