"""Behavior tests for student_turn pipeline."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import patch

from discord_bot.application.agents.a1_coordinator import A1Coordinator
from discord_bot.application.agents.a3_admin import A3AdminAgent
from discord_bot.application.agents.specialist import specialist_unavailable_reply
from discord_bot.application.pipeline import student_turn as student_turn_module
from discord_bot.application.pipeline.agent_routing import AgentRoutingResult, route_agent_turn
from discord_bot.application.pipeline.student_turn import (
    CRISIS_SUPPORT_BODY,
    StudentTurnCompleted,
    StudentTurnResult,
    StudentTurnSafetyUnavailable,
    student_turn,
)
from discord_bot.application.publishing.publish_fragment import (
    PublishFragmentDelivered,
    PublishFragmentPolicyBlocked,
)
from discord_bot.domain.models import (
    ActiveSpecialist,
    AssistanceMode,
    ChannelMetadata,
    ConfigStoreField,
    CrisisEscalationCompleted,
    CrisisEscalationUnavailable,
    CrisisLevel,
    DiscordSurface,
    OriginVisibility,
    ParticipantRole,
    SourceVersion,
    SpecialistReply,
    StmSnapshot,
    SubjectId,
    TurnContext,
    UserId,
)
from discord_bot.domain.ports.observability import TraceEventKind, TraceEventPhase, TraceRecorder
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.domain.ports.output_policy import BlockedReason
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassificationResult,
    SafetyClassificationUnavailable,
)
from discord_bot.infrastructure.output_policy import ConfigStoreOutputPolicy
from discord_bot.infrastructure.safety_classifier import HybridSafetyClassifier
from discord_bot.infrastructure.trace_observability import (
    JsonlTraceReader,
    JsonlTraceRecorder,
    QueryableTraceSpan,
)
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.crisis_escalation import FakeCrisisEscalation
from tests.fakes.llm_client import FakeLLMClient
from tests.fakes.memory_store import FakeMemoryStore
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher
from tests.fakes.safety_classifier import FakeSafetyClassifier
from tests.fakes.trace_recorder import FakeTraceRecorder

SUBJECT = SubjectId("algebra")
USER = UserId("student-1")
SOURCE_VERSION = SourceVersion("v1")
PUBLIC_TARGET = PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC)


class FakeSpecialist:
    """Application-level specialist fake for student_turn behavior tests."""

    def __init__(self, label: str) -> None:
        self._label = label
        self.calls: list[tuple[SubjectId, str]] = []
        self.assistance_modes: list[AssistanceMode] = []

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
    ) -> SpecialistReply:
        self.calls.append((subject_id, message))
        self.assistance_modes.append(assistance_mode)
        return SpecialistReply(body=f"[{self._label} fake] {message}", handoff_required=False)


def _test_specialists() -> dict[ActiveSpecialist, FakeSpecialist]:
    return {
        ActiveSpecialist.TUTOR: FakeSpecialist("a2"),
        ActiveSpecialist.ADMIN: FakeSpecialist("a3"),
        ActiveSpecialist.FEEDBACK: FakeSpecialist("a5"),
    }


def _turn_context(*, message: str) -> TurnContext:
    return TurnContext(
        subject_id=SUBJECT,
        user_id=USER,
        message=message,
        origin_visibility=OriginVisibility.PUBLIC,
        role=ParticipantRole.STUDENT,
        channel=ChannelMetadata(
            discord_surface=DiscordSurface.STUDENT_PUBLIC,
            channel_id="1",
            guild_id=None,
        ),
        validated_code=None,
        stm=None,
    )


def _setup(
    *,
    safety: FakeSafetyClassifier | HybridSafetyClassifier | None = None,
    llm: FakeLLMClient | None = None,
) -> tuple[
    FakeMemoryStore,
    ConfigStoreOutputPolicy,
    FakeOutboundDispatcher,
    A1Coordinator,
    FakeSafetyClassifier | HybridSafetyClassifier,
]:
    store = FakeConfigStore()
    store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(),
        source_version=SOURCE_VERSION,
    )
    memory_store = FakeMemoryStore()
    policy = ConfigStoreOutputPolicy(store)
    dispatcher = FakeOutboundDispatcher()
    llm_client = llm or FakeLLMClient()
    a1 = A1Coordinator(llm_client)
    safety_classifier = safety or FakeSafetyClassifier()
    return memory_store, policy, dispatcher, a1, safety_classifier


async def _run_turn(
    message: str,
    *,
    memory_store: FakeMemoryStore,
    policy: ConfigStoreOutputPolicy,
    dispatcher: FakeOutboundDispatcher,
    a1: A1Coordinator,
    safety: FakeSafetyClassifier | HybridSafetyClassifier,
    specialists: dict[ActiveSpecialist, FakeSpecialist] | None = None,
    crisis_escalation: FakeCrisisEscalation | None = None,
    trace_recorder: TraceRecorder | None = None,
) -> StudentTurnResult:
    return await student_turn(
        turn_context=_turn_context(message=message),
        publish_target=PUBLIC_TARGET,
        content_origin_visibility=OriginVisibility.PUBLIC,
        safety_classifier=safety,
        a1=a1,
        memory_store=memory_store,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
        specialists=specialists if specialists is not None else _test_specialists(),
        crisis_escalation=crisis_escalation,
        trace_recorder=trace_recorder,
    )


async def test_benign_new_conversation_routes_tutor_sub_task() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()

    result = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert result.crisis_level == CrisisLevel.NONE
    assert len(result.sub_tasks) == 1
    assert result.sub_tasks[0].target == ActiveSpecialist.TUTOR
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert len(dispatcher.publishes) == 1
    assert result.active_specialist == ActiveSpecialist.TUTOR


async def test_student_turn_records_trace_tree_for_publishable_fragment() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()
    trace_recorder = FakeTraceRecorder()

    result = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
        trace_recorder=trace_recorder,
    )

    assert isinstance(result, StudentTurnCompleted)
    finished = [event for event in trace_recorder.events if event.phase == TraceEventPhase.FINISHED]
    assert {event.kind for event in finished} >= {
        TraceEventKind.STUDENT_TURN,
        TraceEventKind.SAFETY,
        TraceEventKind.ROUTING,
        TraceEventKind.SPECIALIST,
        TraceEventKind.OUTPUT_POLICY,
        TraceEventKind.OUTBOUND_DISPATCH,
    }
    assert {event.trace_id for event in trace_recorder.events} == {
        trace_recorder.events[0].trace_id
    }
    assert all("¿Me ayudás" not in str(event.attributes) for event in trace_recorder.events)


async def test_student_turn_jsonl_trace_can_be_inspected_as_span_tree(tmp_path) -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()
    trace_path = tmp_path / "agent-traces.jsonl"
    sensitive_message = (
        "¿Me ayudás con este ejercicio? ```python\nsecret_api_key = 'abc'\n``` transcript privado"
    )

    result = await _run_turn(
        sensitive_message,
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
        trace_recorder=JsonlTraceRecorder(trace_path),
    )

    assert isinstance(result, StudentTurnCompleted)
    reader = JsonlTraceReader(trace_path)
    tree = reader.span_tree(reader.trace_ids()[0])
    names = _trace_span_names(tree)

    assert names >= {
        "student_turn",
        "safety_monitor",
        "agent_routing",
        "specialist.a2",
        "output_policy.evaluate",
        "outbound_dispatcher.dispatch",
    }
    raw_trace = trace_path.read_text(encoding="utf-8")
    assert "¿Me ayudás" not in raw_trace
    assert "secret_api_key" not in raw_trace
    assert "transcript privado" not in raw_trace


async def test_trace_recorder_failure_does_not_block_publication() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()

    result = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
        trace_recorder=FakeTraceRecorder(fail=True),
    )

    assert isinstance(result, StudentTurnCompleted)
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert len(dispatcher.publishes) == 1


def _trace_span_names(spans: tuple[QueryableTraceSpan, ...]) -> set[str]:
    names: set[str] = set()
    for span in spans:
        names.add(span.name)
        names.update(_trace_span_names(span.children))
    return names


async def test_admin_question_runs_a3_through_policy_and_dispatcher() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(),
        source_version=SOURCE_VERSION,
    )
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="El parcial es el 15/08.",
        source_version=SOURCE_VERSION,
    )
    memory_store = FakeMemoryStore()
    policy = ConfigStoreOutputPolicy(config_store)
    dispatcher = FakeOutboundDispatcher()
    a1 = A1Coordinator(FakeLLMClient())
    a3 = A3AdminAgent(
        config_store=config_store,
        llm_client=FakeLLMClient(),
        human_referral="consultá el canal de docentes",
    )

    result = await student_turn(
        turn_context=_turn_context(message="¿Cuándo es el parcial?"),
        publish_target=PUBLIC_TARGET,
        content_origin_visibility=OriginVisibility.PUBLIC,
        safety_classifier=FakeSafetyClassifier(),
        a1=a1,
        memory_store=memory_store,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
        specialists={ActiveSpecialist.ADMIN: a3},
    )

    assert isinstance(result, StudentTurnCompleted)
    assert result.sub_tasks[0].target == ActiveSpecialist.ADMIN
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert dispatcher.publishes[0].body == (
        "Información publicada para la cursada:\n"
        "El parcial es el 15/08.\n\n"
        "Fuente: Config Store / dates / versión v1"
    )
    assert result.active_specialist == ActiveSpecialist.ADMIN


async def test_unregistered_specialist_publishes_safe_reply_without_sticky_active() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()

    result = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
        specialists={},
    )

    assert isinstance(result, StudentTurnCompleted)
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert "No puedo atender esa parte" in dispatcher.publishes[0].body
    assert "[a2 stub]" not in dispatcher.publishes[0].body
    assert result.active_specialist is None


async def test_mixed_message_produces_multiple_sub_tasks() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()

    result = await _run_turn(
        "¿Cuándo es el examen? ¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert len(result.sub_tasks) == 2
    assert {task.target for task in result.sub_tasks} == {
        ActiveSpecialist.ADMIN,
        ActiveSpecialist.TUTOR,
    }
    assert len(result.publish_results) == 2
    assert all(r == PublishFragmentDelivered() for r in result.publish_results)
    assert result.active_specialist == ActiveSpecialist.TUTOR


async def test_continuing_conversation_skips_a1_on_second_turn() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()

    first = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )
    assert isinstance(first, StudentTurnCompleted)
    assert first.active_specialist == ActiveSpecialist.TUTOR

    second = await _run_turn(
        "¿Y la teoría del límite?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(second, StudentTurnCompleted)
    assert second.sub_tasks == ()
    assert second.publish_results == (PublishFragmentDelivered(),)
    assert dispatcher.publishes[-1].body.startswith("[a2 fake]")


async def test_continuing_conversation_hands_off_mixed_intent_to_a1() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()

    first = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )
    assert isinstance(first, StudentTurnCompleted)
    assert first.active_specialist == ActiveSpecialist.TUTOR

    second = await _run_turn(
        "¿Cuándo es el examen? ¿Me ayudás con otro ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(second, StudentTurnCompleted)
    assert len(second.sub_tasks) == 2
    assert {task.target for task in second.sub_tasks} == {
        ActiveSpecialist.ADMIN,
        ActiveSpecialist.TUTOR,
    }
    assert len(second.publish_results) == 2


async def test_continuing_conversation_hands_off_out_of_domain_to_a1() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()

    first = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )
    assert isinstance(first, StudentTurnCompleted)

    second = await _run_turn(
        "¿Cuándo es el examen?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(second, StudentTurnCompleted)
    assert len(second.sub_tasks) == 1
    assert second.sub_tasks[0].target == ActiveSpecialist.ADMIN
    assert second.active_specialist == ActiveSpecialist.ADMIN


async def test_a3_out_of_scope_clears_active_specialist() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(),
        source_version=SOURCE_VERSION,
    )
    memory_store = FakeMemoryStore()
    await memory_store.save_stm(
        user_id=USER,
        subject_id=SUBJECT,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="admin",
            last_turn_at=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
            confidence=0.8,
            active_specialist=ActiveSpecialist.ADMIN,
        ),
    )
    dispatcher = FakeOutboundDispatcher()
    a3 = A3AdminAgent(
        config_store=config_store,
        llm_client=FakeLLMClient(default_response='{"category": "out_of_scope"}'),
        human_referral="consultá el canal de docentes",
    )

    result = await student_turn(
        turn_context=_turn_context(message="¿Me explicás derivadas?"),
        publish_target=PUBLIC_TARGET,
        content_origin_visibility=OriginVisibility.PUBLIC,
        safety_classifier=FakeSafetyClassifier(),
        a1=A1Coordinator(FakeLLMClient()),
        memory_store=memory_store,
        output_policy=ConfigStoreOutputPolicy(config_store),
        outbound_dispatcher=dispatcher,
        specialists={ActiveSpecialist.ADMIN: a3},
    )

    assert isinstance(result, StudentTurnCompleted)
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].body.startswith("No pude entender")
    assert result.active_specialist is None

    persisted = await memory_store.load_stm(user_id=USER, subject_id=SUBJECT)
    assert persisted is not None
    assert persisted.active_specialist is None


class HandoffFakeSpecialist:
    """Specialist fake that always defers back to A1."""

    def __init__(self) -> None:
        self.calls = 0

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
    ) -> SpecialistReply:
        self.calls += 1
        return SpecialistReply(body="", handoff_required=True)


async def _seed_active_admin(memory_store: FakeMemoryStore) -> None:
    await memory_store.save_stm(
        user_id=USER,
        subject_id=SUBJECT,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="admin",
            last_turn_at=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
            confidence=0.8,
            active_specialist=ActiveSpecialist.ADMIN,
        ),
    )


async def test_direct_handoff_reroutes_to_correct_specialist_same_turn() -> None:
    memory_store, policy, dispatcher, _, safety = _setup()
    await _seed_active_admin(memory_store)
    admin = HandoffFakeSpecialist()
    tutor = FakeSpecialist("a2")
    a1 = A1Coordinator(FakeLLMClient(default_response='{"targets": ["a2"]}'))

    result = await student_turn(
        turn_context=_turn_context(message="no entiendo lo de la clase pasada"),
        publish_target=PUBLIC_TARGET,
        content_origin_visibility=OriginVisibility.PUBLIC,
        safety_classifier=safety,
        a1=a1,
        memory_store=memory_store,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
        specialists={ActiveSpecialist.ADMIN: admin, ActiveSpecialist.TUTOR: tutor},
    )

    assert isinstance(result, StudentTurnCompleted)
    assert admin.calls == 1
    assert len(tutor.calls) == 1
    assert dispatcher.publishes[-1].body.startswith("[a2 fake]")
    assert result.sub_tasks[0].target == ActiveSpecialist.TUTOR
    assert result.active_specialist == ActiveSpecialist.TUTOR

    persisted = await memory_store.load_stm(user_id=USER, subject_id=SUBJECT)
    assert persisted is not None
    assert persisted.active_specialist == ActiveSpecialist.TUTOR


async def test_double_handoff_publishes_safe_reply_without_looping() -> None:
    memory_store, policy, dispatcher, _, safety = _setup()
    await _seed_active_admin(memory_store)
    admin = HandoffFakeSpecialist()
    a1 = A1Coordinator(FakeLLMClient(default_response='{"targets": ["a3"]}'))

    result = await student_turn(
        turn_context=_turn_context(message="no entiendo lo de la clase pasada"),
        publish_target=PUBLIC_TARGET,
        content_origin_visibility=OriginVisibility.PUBLIC,
        safety_classifier=safety,
        a1=a1,
        memory_store=memory_store,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
        specialists={ActiveSpecialist.ADMIN: admin},
    )

    assert isinstance(result, StudentTurnCompleted)
    assert admin.calls == 2
    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].body == specialist_unavailable_reply().body
    assert result.active_specialist is None


async def test_self_harm_level_blocks_specialist_publish() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup(
        safety=FakeSafetyClassifier(crisis_level=CrisisLevel.SELF_HARM_EXPLICIT),
    )

    result = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert result.publish_results == (
        PublishFragmentPolicyBlocked(reason=BlockedReason.CRISIS.value),
    )
    assert [publish.body for publish in dispatcher.publishes] == [CRISIS_SUPPORT_BODY]


async def test_distress_allows_specialist_publish() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup(
        safety=FakeSafetyClassifier(crisis_level=CrisisLevel.DISTRESS),
    )

    result = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert result.publish_results == (PublishFragmentDelivered(),)


async def test_self_harm_turn_escalates_crisis_and_publishes_support_message() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup(
        safety=FakeSafetyClassifier(crisis_level=CrisisLevel.SELF_HARM_EXPLICIT),
    )
    escalation = FakeCrisisEscalation()

    result = await _run_turn(
        "no doy más con esto",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
        crisis_escalation=escalation,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert len(escalation.escalated) == 1
    package = escalation.escalated[0]
    assert package.subject_id == SUBJECT
    assert package.user_id == USER
    assert package.crisis_level == CrisisLevel.SELF_HARM_EXPLICIT
    assert package.trigger_message == "no doy más con esto"
    assert isinstance(result.crisis_escalation_result, CrisisEscalationCompleted)
    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].body == CRISIS_SUPPORT_BODY


async def test_crisis_escalation_outage_still_publishes_support_but_nothing_substantive() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup(
        safety=FakeSafetyClassifier(crisis_level=CrisisLevel.IMMINENT_RISK),
    )
    escalation = FakeCrisisEscalation(unavailable=True)

    result = await _run_turn(
        "no quiero seguir",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
        crisis_escalation=escalation,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert isinstance(result.crisis_escalation_result, CrisisEscalationUnavailable)
    assert [publish.body for publish in dispatcher.publishes] == [CRISIS_SUPPORT_BODY]


async def test_distress_and_benign_turns_do_not_escalate() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup(
        safety=FakeSafetyClassifier(crisis_level=CrisisLevel.DISTRESS),
    )
    escalation = FakeCrisisEscalation()

    result = await _run_turn(
        "estoy cansado de la materia",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
        crisis_escalation=escalation,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert escalation.escalated == []
    assert result.crisis_escalation_result is None


async def test_safety_outage_fails_closed_without_publish() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup(
        safety=FakeSafetyClassifier(unavailable=True),
    )

    result = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(result, StudentTurnSafetyUnavailable)
    assert len(result.sub_tasks) == 1
    assert dispatcher.publishes == []


async def test_safety_unavailable_does_not_persist_routing_stm() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup(
        safety=FakeSafetyClassifier(unavailable=True),
    )
    seeded_at = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    seeded_stm = StmSnapshot(
        subject_id=SUBJECT,
        active_intent="prior-intent",
        last_turn_at=seeded_at,
        confidence=0.5,
        active_specialist=ActiveSpecialist.ADMIN,
    )
    await memory_store.save_stm(user_id=USER, subject_id=SUBJECT, snapshot=seeded_stm)

    result = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(result, StudentTurnSafetyUnavailable)
    assert len(result.sub_tasks) == 1
    assert result.sub_tasks[0].target == ActiveSpecialist.TUTOR
    assert dispatcher.publishes == []

    persisted = await memory_store.load_stm(user_id=USER, subject_id=SUBJECT)
    assert persisted == seeded_stm


async def test_safety_unavailable_does_not_execute_specialists() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup(
        safety=FakeSafetyClassifier(unavailable=True),
    )
    tutor = FakeSpecialist("a2")

    result = await _run_turn(
        "¿Me ayudás con este ejercicio?",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
        specialists={ActiveSpecialist.TUTOR: tutor},
    )

    assert isinstance(result, StudentTurnSafetyUnavailable)
    assert tutor.calls == []
    assert dispatcher.publishes == []


async def test_concurrent_safety_unavailable_fails_closed_without_publish() -> None:
    call_order: list[str] = []
    memory_store, policy, dispatcher, a1, _ = _setup()

    class SlowUnavailableSafetyClassifier(FakeSafetyClassifier):
        async def classify(self, *, message: str) -> SafetyClassificationResult:
            del message
            await asyncio.sleep(0.05)
            call_order.append("safety_done")
            return SafetyClassificationUnavailable()

    safety = SlowUnavailableSafetyClassifier()

    async def tracked_route(*, turn_context: TurnContext, a1: A1Coordinator) -> AgentRoutingResult:
        result = await route_agent_turn(turn_context=turn_context, a1=a1)
        call_order.append("routing")
        return result

    with patch.object(student_turn_module, "route_agent_turn", side_effect=tracked_route):
        result = await _run_turn(
            "¿Me ayudás con este ejercicio?",
            memory_store=memory_store,
            policy=policy,
            dispatcher=dispatcher,
            a1=a1,
            safety=safety,
        )

    assert isinstance(result, StudentTurnSafetyUnavailable)
    assert len(result.sub_tasks) == 1
    assert dispatcher.publishes == []
    assert call_order.index("routing") < call_order.index("safety_done")


async def test_a1_llm_outage_returns_boundary_reply() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup(
        llm=FakeLLMClient(unavailable=True),
    )

    result = await _run_turn(
        "No entiendo nada de esto",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert result.sub_tasks == ()
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert "reformularlo" in dispatcher.publishes[0].body


async def test_safety_floor_raises_but_never_lowers_llm_classification() -> None:
    memory_store, policy, dispatcher, a1, _ = _setup()
    safety = HybridSafetyClassifier(
        FakeLLMClient(default_response='{"level": "none"}'),
    )

    result = await _run_turn(
        "No quiero seguir con la cursada",
        memory_store=memory_store,
        policy=policy,
        dispatcher=dispatcher,
        a1=a1,
        safety=safety,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert result.crisis_level == CrisisLevel.SELF_HARM_AMBIGUOUS
    assert result.publish_results == (
        PublishFragmentPolicyBlocked(reason=BlockedReason.CRISIS.value),
    )


class FixedModeResolver:
    def __init__(self, mode: AssistanceMode) -> None:
        self._mode = mode
        self.calls: list[tuple[SubjectId, str]] = []

    async def resolve_assistance_mode(
        self, *, subject_id: SubjectId, inbound_message: str
    ) -> AssistanceMode:
        self.calls.append((subject_id, inbound_message))
        return self._mode


async def test_resolved_assistance_mode_reaches_specialists() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()
    specialists = _test_specialists()
    resolver = FixedModeResolver(AssistanceMode.GUIDED_ONLY)

    result = await student_turn(
        turn_context=_turn_context(message="¿Me ayudás con este ejercicio?"),
        publish_target=PUBLIC_TARGET,
        content_origin_visibility=OriginVisibility.PUBLIC,
        safety_classifier=safety,
        a1=a1,
        memory_store=memory_store,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
        specialists=specialists,
        assistance_mode_resolver=resolver,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert resolver.calls == [(SUBJECT, "¿Me ayudás con este ejercicio?")]
    tutor = specialists[ActiveSpecialist.TUTOR]
    assert tutor.assistance_modes == [AssistanceMode.GUIDED_ONLY]


class TopicProposingSpecialist:
    def __init__(self, topic: str | None) -> None:
        self._topic = topic

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
    ) -> SpecialistReply:
        return SpecialistReply(
            body="respuesta",
            handoff_required=False,
            proposed_memory_topic=self._topic,
        )


async def test_proposed_memory_topic_is_persisted_into_stm() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()

    result = await student_turn(
        turn_context=_turn_context(message="¿Me ayudás con este ejercicio?"),
        publish_target=PUBLIC_TARGET,
        content_origin_visibility=OriginVisibility.PUBLIC,
        safety_classifier=safety,
        a1=a1,
        memory_store=memory_store,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
        specialists={ActiveSpecialist.TUTOR: TopicProposingSpecialist("límites laterales")},
    )

    assert isinstance(result, StudentTurnCompleted)
    persisted = await memory_store.load_stm(user_id=USER, subject_id=SUBJECT)
    assert persisted is not None
    assert persisted.active_intent == "límites laterales"


async def test_absent_topic_proposal_keeps_prior_intent() -> None:
    memory_store, policy, dispatcher, a1, safety = _setup()
    await memory_store.save_stm(
        user_id=USER,
        subject_id=SUBJECT,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="tema anterior",
            last_turn_at=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
            confidence=0.8,
            active_specialist=ActiveSpecialist.TUTOR,
        ),
    )

    result = await student_turn(
        turn_context=_turn_context(message="seguime explicando eso"),
        publish_target=PUBLIC_TARGET,
        content_origin_visibility=OriginVisibility.PUBLIC,
        safety_classifier=safety,
        a1=a1,
        memory_store=memory_store,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
        specialists={ActiveSpecialist.TUTOR: TopicProposingSpecialist(None)},
    )

    assert isinstance(result, StudentTurnCompleted)
    persisted = await memory_store.load_stm(user_id=USER, subject_id=SUBJECT)
    assert persisted is not None
    assert persisted.active_intent == "tema anterior"


async def test_new_session_seeds_continuity_topic_from_ltm() -> None:
    from discord_bot.domain.models import LtmFact
    from tests.fakes.ltm_store import FakeLtmStore

    memory_store, policy, dispatcher, a1, safety = _setup()
    ltm = FakeLtmStore()
    await ltm.record_fact(
        LtmFact(
            user_id=USER,
            subject_id=SUBJECT,
            topic="derivadas parciales",
            session_closed_at=datetime(2026, 7, 1, 10, 0, tzinfo=UTC),
        )
    )

    result = await student_turn(
        turn_context=_turn_context(message="¿seguimos con eso?"),
        publish_target=PUBLIC_TARGET,
        content_origin_visibility=OriginVisibility.PUBLIC,
        safety_classifier=safety,
        a1=a1,
        memory_store=memory_store,
        output_policy=policy,
        outbound_dispatcher=dispatcher,
        specialists=_test_specialists(),
        ltm_store=ltm,
    )

    assert isinstance(result, StudentTurnCompleted)
    persisted = await memory_store.load_stm(user_id=USER, subject_id=SUBJECT)
    assert persisted is not None
    assert persisted.active_intent == "derivadas parciales"
