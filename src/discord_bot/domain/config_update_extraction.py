"""Pure validation for A6 configuration proposals."""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigStoreFieldValue,
)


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
    """Keep unique fields backed by an exact non-empty source substring."""
    validated: list[ConfigUpdateExtractionCandidate] = []
    seen: set[ConfigStoreField] = set()
    for candidate in candidates:
        if candidate.field in seen:
            continue
        if not candidate.source_fragment or candidate.source_fragment not in source_text:
            continue
        seen.add(candidate.field)
        validated.append(candidate)
    return tuple(validated)
