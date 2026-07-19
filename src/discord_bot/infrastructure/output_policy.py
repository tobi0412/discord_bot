"""Deterministic OutputPolicy implementation."""

from __future__ import annotations

from discord_bot.domain.assistance_mode_rules import (
    draft_violates_assistance_mode,
    max_assistance_mode,
    solution_request_bump,
)
from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreFieldUnavailable,
)
from discord_bot.domain.crisis import CRISIS_ESCALATION_LEVELS
from discord_bot.domain.models import (
    AssistanceMode,
    DiscordSurface,
    OriginVisibility,
    SubjectId,
)
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.output_policy import (
    BlockedReason,
    OutputPolicy,
    OutputPolicyApproved,
    OutputPolicyBlocked,
    OutputPolicyRequest,
    OutputPolicyResult,
    OutputPolicyUnavailable,
)


class ConfigStoreOutputPolicy(OutputPolicy):
    """Assign assistance_mode and enforce privacy using Config Store floors.

    Also implements AssistanceModeResolver so specialists can shape their
    drafts with the same floors before generation; publish-time evaluation
    stays as the enforcement barrier.
    """

    def __init__(self, config_store: ConfigStore) -> None:
        self._config_store = config_store

    async def resolve_assistance_mode(
        self,
        *,
        subject_id: SubjectId,
        inbound_message: str,
    ) -> AssistanceMode:
        evaluables = await self._config_store.get_active_evaluables(subject_id=subject_id)
        if isinstance(evaluables, ConfigStoreFieldUnavailable):
            # Fail closed: missing active_evaluables → strictest assistance mode.
            return AssistanceMode.REFUSE_SOLUTION
        return max_assistance_mode(
            AssistanceMode.NORMAL,
            *_evaluable_floors(evaluables),
            solution_request_bump(inbound_message),
        )

    async def evaluate(self, request: OutputPolicyRequest) -> OutputPolicyResult:
        if request.crisis_level in CRISIS_ESCALATION_LEVELS:
            return OutputPolicyBlocked(reason=BlockedReason.CRISIS)

        if (
            request.content_origin_visibility == OriginVisibility.DM
            and request.publish_target.discord_surface == DiscordSurface.STUDENT_PUBLIC
            and not request.traced_transfer
        ):
            return OutputPolicyBlocked(reason=BlockedReason.PRIVACY)

        evaluables = await self._config_store.get_active_evaluables(
            subject_id=request.subject_id,
        )
        if isinstance(evaluables, ConfigStoreFieldUnavailable):
            # Fail closed: missing active_evaluables → do not publish.
            return OutputPolicyUnavailable()

        assistance_mode = max_assistance_mode(
            AssistanceMode.NORMAL,
            *_evaluable_floors(evaluables),
            request.fragment.requested_assistance_mode or AssistanceMode.NORMAL,
            solution_request_bump(request.inbound_message),
        )
        if draft_violates_assistance_mode(
            body=request.fragment.body,
            assistance_mode=assistance_mode,
        ):
            return OutputPolicyBlocked(reason=BlockedReason.PEDAGOGICAL)
        return OutputPolicyApproved(assistance_mode=assistance_mode)


def _evaluable_floors(evaluables: tuple[ActiveEvaluable, ...]) -> tuple[AssistanceMode, ...]:
    return tuple(item.assistance_mode_floor for item in evaluables)
