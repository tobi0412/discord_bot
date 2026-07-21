"""Guarded exit to Discord — policy then dispatch for one publishable body."""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.domain.models import (
    CrisisLevel,
    OriginVisibility,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDeliveryOptions,
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.output_policy import (
    OutputPolicy,
    OutputPolicyRequest,
)
from discord_bot.domain.turn import SpecialistReply


@dataclass(frozen=True, slots=True)
class GuardedPublishSkipped:
    """Nothing substantive to publish (empty body)."""


@dataclass(frozen=True, slots=True)
class GuardedPublishPolicyBlocked:
    """OutputPolicy blocked the body before dispatch."""

    reason: str


@dataclass(frozen=True, slots=True)
class GuardedPublishPolicyUnavailable:
    """OutputPolicy could not run; fail closed."""


@dataclass(frozen=True, slots=True)
class GuardedPublishDelivered:
    """Body passed policy and was delivered."""


@dataclass(frozen=True, slots=True)
class GuardedPublishDeliveryFailed:
    """Body passed policy but delivery failed."""

    reason: str


@dataclass(frozen=True, slots=True)
class GuardedPublishDispatchUnavailable:
    """OutboundDispatcher could not run; fail closed."""


GuardedPublishResult = (
    GuardedPublishSkipped
    | GuardedPublishPolicyBlocked
    | GuardedPublishPolicyUnavailable
    | GuardedPublishDelivered
    | GuardedPublishDeliveryFailed
    | GuardedPublishDispatchUnavailable
)


async def guarded_publish(
    *,
    body: str,
    inbound_message: str,
    subject_id: SubjectId,
    user_id: UserId,
    content_origin_visibility: OriginVisibility,
    publish_target: PublishTarget,
    output_policy: OutputPolicy,
    outbound_dispatcher: OutboundDispatcher,
    crisis_level: CrisisLevel = CrisisLevel.NONE,
    traced_transfer: bool = False,
    reply_to_message_id: str | None = None,
) -> GuardedPublishResult:
    """Run OutputPolicy then OutboundDispatcher for one publishable body."""
    if not body.strip():
        return GuardedPublishSkipped()

    policy_result = await output_policy.evaluate(
        OutputPolicyRequest(
            fragment=SpecialistReply(body=body, handoff_required=False),
            inbound_message=inbound_message,
            subject_id=subject_id,
            content_origin_visibility=content_origin_visibility,
            publish_target=publish_target,
            crisis_level=crisis_level,
            traced_transfer=traced_transfer,
        )
    )
    block_reason = policy_result.block_reason_value()
    if block_reason is not None:
        return GuardedPublishPolicyBlocked(reason=block_reason)
    assistance_mode = policy_result.approved_assistance_mode()
    if assistance_mode is None:
        return GuardedPublishPolicyUnavailable()

    delivery_options = (
        None
        if reply_to_message_id is None
        else OutboundDeliveryOptions(reply_to_message_id=reply_to_message_id)
    )

    dispatch_result = await outbound_dispatcher.dispatch(
        OutboundDispatchRequest(
            body=body,
            assistance_mode=assistance_mode,
            publish_target=publish_target,
            subject_id=subject_id,
            user_id=user_id,
            delivery_options=delivery_options,
        )
    )
    if dispatch_result.is_unavailable():
        return GuardedPublishDispatchUnavailable()
    failure_reason = dispatch_result.delivery_failure_reason()
    if failure_reason is not None:
        return GuardedPublishDeliveryFailed(reason=failure_reason)
    return GuardedPublishDelivered()
