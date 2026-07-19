"""Publishing orchestration — guarded exit to Discord."""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.domain.models import (
    CrisisLevel,
    OriginVisibility,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.output_policy import (
    OutputPolicy,
    OutputPolicyRequest,
)
from discord_bot.domain.turn import SpecialistReply
from discord_bot.graph.langsmith_observability import ObservabilityOutcome


@dataclass(frozen=True, slots=True)
class PublishFragmentSkipped:
    """Nothing substantive to publish (empty body / handoff-only)."""

    def observability_outcome(self) -> ObservabilityOutcome:
        return ObservabilityOutcome.SKIPPED


@dataclass(frozen=True, slots=True)
class PublishFragmentPolicyBlocked:
    """OutputPolicy blocked the fragment before dispatch."""

    reason: str

    def observability_outcome(self) -> ObservabilityOutcome:
        return ObservabilityOutcome.BLOCKED


@dataclass(frozen=True, slots=True)
class PublishFragmentPolicyUnavailable:
    """OutputPolicy could not run; fail closed."""

    def observability_outcome(self) -> ObservabilityOutcome:
        return ObservabilityOutcome.UNAVAILABLE


@dataclass(frozen=True, slots=True)
class PublishFragmentDelivered:
    """Fragment passed policy and was delivered."""

    def observability_outcome(self) -> ObservabilityOutcome:
        return ObservabilityOutcome.OK


@dataclass(frozen=True, slots=True)
class PublishFragmentDeliveryFailed:
    """Fragment passed policy but delivery failed."""

    reason: str

    def observability_outcome(self) -> ObservabilityOutcome:
        return ObservabilityOutcome.FAILED


@dataclass(frozen=True, slots=True)
class PublishFragmentDispatchUnavailable:
    """OutboundDispatcher could not run; fail closed."""

    def observability_outcome(self) -> ObservabilityOutcome:
        return ObservabilityOutcome.UNAVAILABLE


PublishFragmentResult = (
    PublishFragmentSkipped
    | PublishFragmentPolicyBlocked
    | PublishFragmentPolicyUnavailable
    | PublishFragmentDelivered
    | PublishFragmentDeliveryFailed
    | PublishFragmentDispatchUnavailable
)


async def publish_fragment(
    *,
    fragment: SpecialistReply,
    inbound_message: str,
    subject_id: SubjectId,
    user_id: UserId,
    content_origin_visibility: OriginVisibility,
    publish_target: PublishTarget,
    output_policy: OutputPolicy,
    outbound_dispatcher: OutboundDispatcher,
    crisis_level: CrisisLevel = CrisisLevel.NONE,
) -> PublishFragmentResult:
    """Run policy then dispatch for one specialist fragment."""
    if not fragment.body.strip():
        return PublishFragmentSkipped()

    policy_result = await output_policy.evaluate(
        OutputPolicyRequest(
            fragment=fragment,
            inbound_message=inbound_message,
            subject_id=subject_id,
            content_origin_visibility=content_origin_visibility,
            publish_target=publish_target,
            crisis_level=crisis_level,
        )
    )
    block_reason = policy_result.block_reason_value()
    if block_reason is not None:
        return PublishFragmentPolicyBlocked(reason=block_reason)
    assistance_mode = policy_result.approved_assistance_mode()
    if assistance_mode is None:
        return PublishFragmentPolicyUnavailable()

    dispatch_result = await outbound_dispatcher.dispatch(
        OutboundDispatchRequest(
            body=fragment.body,
            assistance_mode=assistance_mode,
            publish_target=publish_target,
            subject_id=subject_id,
            user_id=user_id,
        )
    )
    if dispatch_result.is_unavailable():
        return PublishFragmentDispatchUnavailable()
    failure_reason = dispatch_result.delivery_failure_reason()
    if failure_reason is not None:
        return PublishFragmentDeliveryFailed(reason=failure_reason)
    return PublishFragmentDelivered()
