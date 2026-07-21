"""Thin shim over guarded_publish for turn-graph SpecialistReply publishes."""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.domain.models import (
    CrisisLevel,
    OriginVisibility,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import OutboundDispatcher, PublishTarget
from discord_bot.domain.ports.output_policy import OutputPolicy
from discord_bot.domain.turn import SpecialistReply
from discord_bot.graph.langsmith_observability import ObservabilityOutcome
from discord_bot.graph.publishing.guarded_publish import (
    GuardedPublishDelivered,
    GuardedPublishDeliveryFailed,
    GuardedPublishDispatchUnavailable,
    GuardedPublishPolicyBlocked,
    GuardedPublishPolicyUnavailable,
    GuardedPublishResult,
    GuardedPublishSkipped,
    guarded_publish,
)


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


def _to_publish_fragment_result(result: GuardedPublishResult) -> PublishFragmentResult:
    match result:
        case GuardedPublishSkipped():
            return PublishFragmentSkipped()
        case GuardedPublishPolicyBlocked(reason=reason):
            return PublishFragmentPolicyBlocked(reason=reason)
        case GuardedPublishPolicyUnavailable():
            return PublishFragmentPolicyUnavailable()
        case GuardedPublishDelivered():
            return PublishFragmentDelivered()
        case GuardedPublishDeliveryFailed(reason=reason):
            return PublishFragmentDeliveryFailed(reason=reason)
        case GuardedPublishDispatchUnavailable():
            return PublishFragmentDispatchUnavailable()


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
    reply_to_message_id: str | None = None,
) -> PublishFragmentResult:
    """Run guarded_publish for one specialist fragment."""
    result = await guarded_publish(
        body=fragment.body,
        inbound_message=inbound_message,
        subject_id=subject_id,
        user_id=user_id,
        content_origin_visibility=content_origin_visibility,
        publish_target=publish_target,
        output_policy=output_policy,
        outbound_dispatcher=outbound_dispatcher,
        crisis_level=crisis_level,
        reply_to_message_id=reply_to_message_id,
    )
    return _to_publish_fragment_result(result)
