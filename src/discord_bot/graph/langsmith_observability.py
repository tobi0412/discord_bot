"""Safe metadata attachment for LangSmith auto-instrumented runs."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from langsmith.run_helpers import get_current_run_tree

from discord_bot.domain.models import (
    AssistanceMode,
    CrisisLevel,
    OriginVisibility,
    SubjectId,
    UserId,
)


class ObservabilityOutcome(StrEnum):
    """Small content-free outcome vocabulary for run metadata."""

    OK = "ok"
    SKIPPED = "skipped"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


_OUTCOME_PRIORITY = {
    ObservabilityOutcome.SKIPPED: 0,
    ObservabilityOutcome.OK: 1,
    ObservabilityOutcome.BLOCKED: 2,
    ObservabilityOutcome.UNAVAILABLE: 3,
    ObservabilityOutcome.FAILED: 4,
}


def worst_observability_outcome(
    outcomes: Iterable[ObservabilityOutcome],
) -> ObservabilityOutcome:
    """Return the most severe content-free outcome, or skipped for no work."""
    return max(
        outcomes,
        key=_OUTCOME_PRIORITY.__getitem__,
        default=ObservabilityOutcome.SKIPPED,
    )


def attach_run_metadata(
    *,
    subject_id: SubjectId | None = None,
    user_id: UserId | None = None,
    origin_visibility: OriginVisibility | None = None,
    assistance_mode: AssistanceMode | None = None,
    outcome: ObservabilityOutcome | None = None,
    crisis_level: CrisisLevel | None = None,
) -> None:
    """Attach only the allowlisted scalar metadata to the current automatic run.

    LangSmith is operational observability, so an SDK/context failure must never
    change turn behavior. The explicit signature prevents message bodies, code,
    exception text, or arbitrary tags from reaching run metadata.
    """
    metadata: dict[str, str] = {}
    if subject_id is not None:
        metadata["subject_id"] = str(subject_id)
    if user_id is not None:
        metadata["user_id"] = str(user_id)
    if origin_visibility is not None:
        metadata["origin_visibility"] = origin_visibility.value
    if assistance_mode is not None:
        metadata["assistance_mode"] = assistance_mode.value
    if outcome is not None:
        metadata["outcome"] = outcome.value
    if crisis_level is not None:
        metadata["crisis_level"] = crisis_level.value
    if not metadata:
        return
    try:
        run = get_current_run_tree()
        if run is not None:
            run.add_metadata(metadata)
    except Exception:
        return
