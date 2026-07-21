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


class ObservabilityRoutingKind(StrEnum):
    """How the turn entered specialist work — content-free routing label."""

    DECOMPOSITION = "decomposition"
    BOUNDARY = "boundary"
    STICKY = "sticky"
    HANDOFF_REROUTE = "handoff_reroute"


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
    agent_id: str | None = None,
    routing_kind: ObservabilityRoutingKind | None = None,
    specialist_targets: str | None = None,
    citation_count: int | None = None,
    critique_passed: bool | None = None,
    config_fields_read: str | None = None,
    feedback_axes: str | None = None,
    hostile: bool | None = None,
    eligible_count: int | None = None,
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
    if agent_id is not None:
        metadata["agent_id"] = agent_id
    if routing_kind is not None:
        metadata["routing_kind"] = routing_kind.value
    if specialist_targets is not None:
        metadata["specialist_targets"] = specialist_targets
    if citation_count is not None:
        metadata["citation_count"] = str(citation_count)
    if critique_passed is not None:
        metadata["critique_passed"] = "true" if critique_passed else "false"
    if config_fields_read is not None:
        metadata["config_fields_read"] = config_fields_read
    if feedback_axes is not None:
        metadata["feedback_axes"] = feedback_axes
    if hostile is not None:
        metadata["hostile"] = "true" if hostile else "false"
    if eligible_count is not None:
        metadata["eligible_count"] = str(eligible_count)
    if not metadata:
        return
    try:
        run = get_current_run_tree()
        if run is not None:
            run.add_metadata(metadata)
    except Exception:
        return
