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
    OutboundDispatchFailed,
    OutboundDispatchRequest,
    OutboundDispatchUnavailable,
    PublishTarget,
)
from discord_bot.domain.ports.output_policy import (
    OutputPolicy,
    OutputPolicyBlocked,
    OutputPolicyRequest,
    OutputPolicyUnavailable,
)
from discord_bot.domain.turn import SpecialistReply


@dataclass(frozen=True, slots=True)
class PublishFragmentSkipped:
    """Nothing substantive to publish (empty body / handoff-only)."""


@dataclass(frozen=True, slots=True)
class PublishFragmentPolicyBlocked:
    """OutputPolicy blocked the fragment before dispatch."""

    reason: str


@dataclass(frozen=True, slots=True)
class PublishFragmentPolicyUnavailable:
    """OutputPolicy could not run; fail closed."""


@dataclass(frozen=True, slots=True)
class PublishFragmentDelivered:
    """Fragment passed policy and was delivered."""


@dataclass(frozen=True, slots=True)
class PublishFragmentDeliveryFailed:
    """Fragment passed policy but delivery failed."""

    reason: str


@dataclass(frozen=True, slots=True)
class PublishFragmentDispatchUnavailable:
    """OutboundDispatcher could not run; fail closed."""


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
    if isinstance(policy_result, OutputPolicyBlocked):
        return PublishFragmentPolicyBlocked(reason=policy_result.reason.value)
    if isinstance(policy_result, OutputPolicyUnavailable):
        return PublishFragmentPolicyUnavailable()

    dispatch_result = await outbound_dispatcher.dispatch(
        OutboundDispatchRequest(
            body=fragment.body,
            assistance_mode=policy_result.assistance_mode,
            publish_target=publish_target,
            subject_id=subject_id,
            user_id=user_id,
        )
    )
    if isinstance(dispatch_result, OutboundDispatchUnavailable):
        return PublishFragmentDispatchUnavailable()
    if isinstance(dispatch_result, OutboundDispatchFailed):
        return PublishFragmentDeliveryFailed(reason=dispatch_result.reason)
    return PublishFragmentDelivered()
