"""Publishing orchestration — guarded exit to Discord."""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.application.observability import (
    observe_async,
    trace_recorder_or_noop,
)
from discord_bot.domain.models import (
    CrisisLevel,
    OriginVisibility,
    SpecialistReply,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.observability import TraceEventKind, TraceOutcome, TraceRecorder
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
    trace_recorder: TraceRecorder | None = None,
) -> PublishFragmentResult:
    """Run policy then dispatch for one specialist fragment."""
    recorder = trace_recorder_or_noop(trace_recorder)
    if not fragment.body.strip():
        return PublishFragmentSkipped()

    policy_result = await observe_async(
        recorder,
        kind=TraceEventKind.OUTPUT_POLICY,
        name="output_policy.evaluate",
        subject_id=subject_id,
        user_id=user_id,
        attributes={
            "content_origin_visibility": content_origin_visibility.value,
            "crisis_level": crisis_level.value,
            "publish_target": _publish_target_kind(publish_target),
        },
        operation=lambda: output_policy.evaluate(
            OutputPolicyRequest(
                fragment=fragment,
                inbound_message=inbound_message,
                subject_id=subject_id,
                content_origin_visibility=content_origin_visibility,
                publish_target=publish_target,
                crisis_level=crisis_level,
            )
        ),
        outcome_from_result=_output_policy_trace_outcome,
    )
    if isinstance(policy_result, OutputPolicyBlocked):
        return PublishFragmentPolicyBlocked(reason=policy_result.reason.value)
    if isinstance(policy_result, OutputPolicyUnavailable):
        return PublishFragmentPolicyUnavailable()

    dispatch_result = await observe_async(
        recorder,
        kind=TraceEventKind.OUTBOUND_DISPATCH,
        name="outbound_dispatcher.dispatch",
        subject_id=subject_id,
        user_id=user_id,
        attributes={
            "assistance_mode": policy_result.assistance_mode.value,
            "publish_target": _publish_target_kind(publish_target),
        },
        operation=lambda: outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=fragment.body,
                assistance_mode=policy_result.assistance_mode,
                publish_target=publish_target,
                subject_id=subject_id,
                user_id=user_id,
            )
        ),
        outcome_from_result=_outbound_dispatch_trace_outcome,
    )
    if isinstance(dispatch_result, OutboundDispatchUnavailable):
        return PublishFragmentDispatchUnavailable()
    if isinstance(dispatch_result, OutboundDispatchFailed):
        return PublishFragmentDeliveryFailed(reason=dispatch_result.reason)
    return PublishFragmentDelivered()


def _output_policy_trace_outcome(result: object) -> TraceOutcome:
    if isinstance(result, OutputPolicyBlocked):
        return TraceOutcome.BLOCKED
    if isinstance(result, OutputPolicyUnavailable):
        return TraceOutcome.UNAVAILABLE
    return TraceOutcome.OK


def _outbound_dispatch_trace_outcome(result: object) -> TraceOutcome:
    if isinstance(result, OutboundDispatchUnavailable):
        return TraceOutcome.UNAVAILABLE
    if isinstance(result, OutboundDispatchFailed):
        return TraceOutcome.FAILED
    return TraceOutcome.OK


def _publish_target_kind(publish_target: PublishTarget) -> str:
    if publish_target.channel_id is not None:
        return "channel"
    if publish_target.discord_surface is not None:
        return f"surface:{publish_target.discord_surface.value}"
    return "dm"
