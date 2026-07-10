"""Behavior tests for publish_fragment orchestration."""

from __future__ import annotations

import asyncio

from discord_bot.application.publishing.publish_fragment import (
    PublishFragmentDelivered,
    PublishFragmentDispatchUnavailable,
    PublishFragmentPolicyBlocked,
    PublishFragmentPolicyUnavailable,
    PublishFragmentSkipped,
    publish_fragment,
)
from discord_bot.domain.models import (
    ActiveEvaluable,
    AssistanceMode,
    ConfigStoreField,
    DiscordSurface,
    OriginVisibility,
    SourceVersion,
    SpecialistReply,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.observability import TraceEventKind, TraceEventPhase, TraceOutcome
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.domain.ports.output_policy import (
    BlockedReason,
    OutputPolicy,
    OutputPolicyApproved,
    OutputPolicyRequest,
    OutputPolicyResult,
)
from discord_bot.infrastructure.output_policy import ConfigStoreOutputPolicy
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher
from tests.fakes.trace_recorder import FakeTraceRecorder

SUBJECT = SubjectId("algebra")
USER = UserId("student-1")
SOURCE_VERSION = SourceVersion("v1")
PUBLIC_TARGET = PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC)


def _setup(
    *,
    evaluables: tuple[ActiveEvaluable, ...] = (),
) -> tuple[ConfigStoreOutputPolicy, FakeOutboundDispatcher]:
    store = FakeConfigStore()
    store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=evaluables,
        source_version=SOURCE_VERSION,
    )
    return ConfigStoreOutputPolicy(store), FakeOutboundDispatcher()


async def test_happy_path_delivers_and_records_publish() -> None:
    policy, dispatcher = _setup()
    fragment = SpecialistReply(body="Mirá este hint.", handoff_required=False)

    result = await publish_fragment(
        fragment=fragment,
        inbound_message="¿Me das una pista?",
        subject_id=SUBJECT,
        user_id=USER,
        content_origin_visibility=OriginVisibility.PUBLIC,
        publish_target=PUBLIC_TARGET,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
    )

    assert result == PublishFragmentDelivered()
    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].body == fragment.body
    assert dispatcher.publishes[0].assistance_mode == AssistanceMode.NORMAL


async def test_privacy_block_does_not_dispatch() -> None:
    policy, dispatcher = _setup()
    fragment = SpecialistReply(body="Contenido privado.", handoff_required=False)

    result = await publish_fragment(
        fragment=fragment,
        inbound_message="¿Me das una pista?",
        subject_id=SUBJECT,
        user_id=USER,
        content_origin_visibility=OriginVisibility.DM,
        publish_target=PUBLIC_TARGET,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
    )

    assert result == PublishFragmentPolicyBlocked(reason=BlockedReason.PRIVACY.value)
    assert dispatcher.publishes == []


async def test_pedagogical_block_does_not_dispatch() -> None:
    policy, dispatcher = _setup(
        evaluables=(ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),)
    )
    fragment = SpecialistReply(
        body="Respuesta final: entregá x = 2.",
        handoff_required=False,
    )

    result = await publish_fragment(
        fragment=fragment,
        inbound_message="¿Me das una pista?",
        subject_id=SUBJECT,
        user_id=USER,
        content_origin_visibility=OriginVisibility.PUBLIC,
        publish_target=PUBLIC_TARGET,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
    )

    assert result == PublishFragmentPolicyBlocked(reason=BlockedReason.PEDAGOGICAL.value)
    assert dispatcher.publishes == []


async def test_pedagogical_block_records_blocked_policy_trace_without_body() -> None:
    policy, dispatcher = _setup(
        evaluables=(ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),)
    )
    trace_recorder = FakeTraceRecorder()

    result = await publish_fragment(
        fragment=SpecialistReply(body="Respuesta final: entregá x = 2.", handoff_required=False),
        inbound_message="¿Me das una pista?",
        subject_id=SUBJECT,
        user_id=USER,
        content_origin_visibility=OriginVisibility.PUBLIC,
        publish_target=PUBLIC_TARGET,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
        trace_recorder=trace_recorder,
    )

    finished = [
        event
        for event in trace_recorder.events
        if event.phase == TraceEventPhase.FINISHED and event.kind == TraceEventKind.OUTPUT_POLICY
    ]
    assert result == PublishFragmentPolicyBlocked(reason=BlockedReason.PEDAGOGICAL.value)
    assert finished[0].outcome == TraceOutcome.BLOCKED
    assert "Respuesta final" not in str(finished[0].attributes)
    assert dispatcher.publishes == []


async def test_policy_unavailable_fails_closed_without_dispatch() -> None:
    store = FakeConfigStore()
    policy = ConfigStoreOutputPolicy(store)
    dispatcher = FakeOutboundDispatcher()
    fragment = SpecialistReply(body="Hola.", handoff_required=False)

    result = await publish_fragment(
        fragment=fragment,
        inbound_message="¿Me das una pista?",
        subject_id=SUBJECT,
        user_id=USER,
        content_origin_visibility=OriginVisibility.PUBLIC,
        publish_target=PUBLIC_TARGET,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
    )

    assert result == PublishFragmentPolicyUnavailable()
    assert dispatcher.publishes == []


async def test_dispatcher_unavailable_fails_closed_without_recording() -> None:
    policy, dispatcher = _setup()
    dispatcher.unavailable = True
    fragment = SpecialistReply(body="Hola.", handoff_required=False)

    result = await publish_fragment(
        fragment=fragment,
        inbound_message="¿Me das una pista?",
        subject_id=SUBJECT,
        user_id=USER,
        content_origin_visibility=OriginVisibility.PUBLIC,
        publish_target=PUBLIC_TARGET,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
    )

    assert result == PublishFragmentDispatchUnavailable()
    assert dispatcher.publishes == []


async def test_empty_body_skips_policy_and_dispatch() -> None:
    class SpyOutputPolicy(OutputPolicy):
        def __init__(self) -> None:
            self.called = False

        async def evaluate(self, request: OutputPolicyRequest) -> OutputPolicyResult:
            self.called = True
            return OutputPolicyApproved(assistance_mode=AssistanceMode.NORMAL)

    policy = SpyOutputPolicy()
    dispatcher = FakeOutboundDispatcher()
    fragment = SpecialistReply(body="   ", handoff_required=True)

    result = await publish_fragment(
        fragment=fragment,
        inbound_message="¿Me das una pista?",
        subject_id=SUBJECT,
        user_id=USER,
        content_origin_visibility=OriginVisibility.PUBLIC,
        publish_target=PUBLIC_TARGET,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
    )

    assert result == PublishFragmentSkipped()
    assert policy.called is False
    assert dispatcher.publishes == []


async def test_independent_fragments_publish_separately() -> None:
    policy, dispatcher = _setup()

    first, second = await asyncio.gather(
        publish_fragment(
            fragment=SpecialistReply(body="Primero.", handoff_required=False),
            inbound_message="Primera pregunta.",
            subject_id=SUBJECT,
            user_id=USER,
            content_origin_visibility=OriginVisibility.PUBLIC,
            publish_target=PUBLIC_TARGET,
            output_policy=policy,
            outbound_dispatcher=dispatcher,
        ),
        publish_fragment(
            fragment=SpecialistReply(body="Segundo.", handoff_required=False),
            inbound_message="Segunda pregunta.",
            subject_id=SUBJECT,
            user_id=USER,
            content_origin_visibility=OriginVisibility.PUBLIC,
            publish_target=PUBLIC_TARGET,
            output_policy=policy,
            outbound_dispatcher=dispatcher,
        ),
    )

    assert first == PublishFragmentDelivered()
    assert second == PublishFragmentDelivered()
    assert len(dispatcher.publishes) == 2
    bodies = {publish.body for publish in dispatcher.publishes}
    assert bodies == {"Primero.", "Segundo."}
