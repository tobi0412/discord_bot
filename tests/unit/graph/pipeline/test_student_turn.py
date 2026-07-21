"""Behavior tests for student_turn — driven through build_student_turn (#128).

Exercises the compiled turn_graph and session wrapper through the gateway-facing
facade over an ``InMemorySaver`` + ``InMemoryStore``. Cross-turn continuity comes
from a shared checkpointer + session pointer (a shared clock keeps consecutive
turns inside the 30-min window).
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.config_update import ConfigStoreField
from discord_bot.domain.crisis import (
    CRISIS_SUPPORT_BODY,
    CrisisEscalationCompleted,
    GatewayUnavailable,
)
from discord_bot.domain.fail_closed_reply import (
    CONFIG_SETUP_REQUIRED_BODY,
    HARD_FAIL_CLOSED_BODY,
)
from discord_bot.domain.models import (
    AssistanceMode,
    CrisisLevel,
    DiscordChannelId,
    DiscordSurface,
    OriginVisibility,
    ParticipantRole,
    SourceVersion,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchRequest,
    OutboundDispatchResult,
    PublishTarget,
)
from discord_bot.domain.ports.output_policy import (
    BlockedReason,
    OutputPolicy,
    OutputPolicyRequest,
    OutputPolicyResult,
    OutputPolicyUnavailable,
)
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassificationResult,
    SafetyClassificationUnavailable,
)
from discord_bot.domain.specialist_reply import specialist_unavailable_reply
from discord_bot.domain.turn import (
    ActiveSpecialist,
    ChannelMetadata,
    InputExtractionRejected,
    InputExtractionRejectionReason,
    SpecialistReply,
    StmSnapshot,
    TurnContext,
    ValidatedCode,
)
from discord_bot.graph import langsmith_observability
from discord_bot.graph.agents.a1_coordinator import A1Coordinator, A1Result
from discord_bot.graph.agents.a3_admin import A3AdminAgent
from discord_bot.graph.agents.specialist import SpecialistRegistry
from discord_bot.graph.memory.session_lifecycle import SessionLifecycle
from discord_bot.graph.memory.session_memory import SessionMemory, SessionPointer
from discord_bot.graph.pipeline.student_turn import (
    StudentTurnCompleted,
    StudentTurnFailClosed,
    StudentTurnResult,
    StudentTurnSafetyUnavailable,
    build_student_turn,
)
from discord_bot.graph.publishing.publish_fragment import (
    PublishFragmentDelivered,
    PublishFragmentPolicyBlocked,
    PublishFragmentPolicyUnavailable,
)
from discord_bot.infrastructure.output_policy import ConfigStoreOutputPolicy
from discord_bot.infrastructure.safety_classifier import HybridSafetyClassifier
from tests.fakes.chat_model import FakeToolCallingChatModel, tool_call
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.crisis_escalation import FakeCrisisEscalation
from tests.fakes.crisis_level_llm import FakeCrisisLevelLlm
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher
from tests.fakes.safety_classifier import FakeSafetyClassifier
from tests.unit.graph.memory._helpers import write_stm_checkpoint

SUBJECT = SubjectId("algebra")
USER = UserId("student-1")
SOURCE_VERSION = SourceVersion("v1")
PUBLIC_TARGET = PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC)
_BASE_NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)


class FakeSpecialist:
    """Application-level specialist fake for student_turn behavior tests."""

    def __init__(self, label: str) -> None:
        self._label = label
        self.calls: list[tuple[SubjectId, str]] = []
        self.assistance_modes: list[AssistanceMode] = []
        self.validated_codes: list[ValidatedCode | None] = []

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        self.calls.append((subject_id, message))
        self.assistance_modes.append(assistance_mode)
        self.validated_codes.append(validated_code)
        return SpecialistReply(body=f"[{self._label} fake] {message}", handoff_required=False)


def _test_specialists() -> dict[ActiveSpecialist, FakeSpecialist]:
    return {
        ActiveSpecialist.TUTOR: FakeSpecialist("a2"),
        ActiveSpecialist.ADMIN: FakeSpecialist("a3"),
        ActiveSpecialist.FEEDBACK: FakeSpecialist("a5"),
    }


def _seeded_config_store() -> FakeConfigStore:
    store = FakeConfigStore()
    store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(),
        source_version=SOURCE_VERSION,
    )
    return store


def _turn_context(
    *,
    message: str,
    validated_code: ValidatedCode | None = None,
    input_rejection: InputExtractionRejected | None = None,
) -> TurnContext:
    return TurnContext(
        subject_id=SUBJECT,
        user_id=USER,
        message=message,
        origin_visibility=OriginVisibility.PUBLIC,
        role=ParticipantRole.STUDENT,
        channel=ChannelMetadata(
            discord_surface=DiscordSurface.STUDENT_PUBLIC,
            channel_id=DiscordChannelId("1"),
            guild_id=None,
        ),
        validated_code=validated_code,
        stm=None,
        input_rejection=input_rejection,
    )


class _Harness:
    """Drives build_student_turn over one shared checkpointer + Store + clock."""

    def __init__(
        self,
        *,
        safety: FakeSafetyClassifier | HybridSafetyClassifier | None = None,
        chat_model: FakeToolCallingChatModel | None = None,
        config_store: FakeConfigStore | None = None,
        output_policy: OutputPolicy | None = None,
        dispatcher: FakeOutboundDispatcher | None = None,
    ) -> None:
        self.config_store = config_store or _seeded_config_store()
        self.policy: OutputPolicy = output_policy or ConfigStoreOutputPolicy(self.config_store)
        self.dispatcher = dispatcher or FakeOutboundDispatcher()
        self.a1 = A1Coordinator(chat_model or FakeToolCallingChatModel([]))
        self.safety = safety or FakeSafetyClassifier()
        self.saver = InMemorySaver()
        self.session_memory = SessionMemory(store=InMemoryStore(), saver=self.saver)
        self._clock = [_BASE_NOW]

    async def run(
        self,
        message: str,
        *,
        a1: A1Coordinator | None = None,
        specialists: SpecialistRegistry | None = None,
        crisis_escalation: FakeCrisisEscalation | None = None,
        assistance_mode_resolver: object | None = None,
        validated_code: ValidatedCode | None = None,
        input_rejection: InputExtractionRejected | None = None,
        advance_minutes: int = 1,
    ) -> StudentTurnResult:
        student_turn = build_student_turn(
            saver=self.saver,
            session_memory=self.session_memory,
            session_lifecycle=SessionLifecycle(
                session_memory=self.session_memory, now=lambda: self._clock[0]
            ),
            safety_classifier=self.safety,
            a1=a1 or self.a1,
            output_policy=self.policy,
            outbound_dispatcher=self.dispatcher,
            specialists=specialists if specialists is not None else _test_specialists(),
            crisis_escalation=crisis_escalation,
            assistance_mode_resolver=assistance_mode_resolver,  # type: ignore[arg-type]
            now=lambda: self._clock[0],
        )
        result = await student_turn(
            turn_context=_turn_context(
                message=message,
                validated_code=validated_code,
                input_rejection=input_rejection,
            ),
            publish_target=PUBLIC_TARGET,
            content_origin_visibility=OriginVisibility.PUBLIC,
        )
        self._clock[0] = self._clock[0] + timedelta(minutes=advance_minutes)
        return result

    async def seed_session(
        self, snapshot: StmSnapshot, *, pointer_last_turn_at: datetime | None = None
    ) -> None:
        """Seed a reusable session: a checkpoint STM + a pointer inside the window."""
        snapshot = replace(
            snapshot,
            origin_visibility=snapshot.origin_visibility or OriginVisibility.PUBLIC,
            active_intent_origin_visibility=(
                snapshot.active_intent_origin_visibility
                or (OriginVisibility.PUBLIC if snapshot.active_intent is not None else None)
            ),
        )
        await write_stm_checkpoint(
            self.saver,
            user_id=USER,
            subject_id=SUBJECT,
            session_token="seed",
            snapshot=snapshot,
        )
        await self.session_memory.put_pointer(
            user_id=USER,
            subject_id=SUBJECT,
            pointer=SessionPointer(
                session_token="seed",
                last_turn_at=pointer_last_turn_at or self._clock[0],
                active_intent=snapshot.active_intent,
                origin_visibility=OriginVisibility.PUBLIC,
            ),
        )

    async def seed_ltm(self, *, topic: str, session_closed_at: datetime) -> None:
        await self.session_memory.record_close_fact(
            user_id=USER,
            subject_id=SUBJECT,
            topic=topic,
            session_closed_at=session_closed_at,
            origin_visibility=OriginVisibility.PUBLIC,
        )

    async def persisted_stm(self) -> StmSnapshot | None:
        pointer = await self.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
        if pointer is None:
            return None
        return await self.session_memory.read_stm(
            user_id=USER, subject_id=SUBJECT, session_token=pointer.session_token
        )


async def test_benign_new_conversation_routes_tutor_sub_task() -> None:
    harness = _Harness()

    result = await harness.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnCompleted)
    assert result.crisis_level == CrisisLevel.NONE
    assert len(result.sub_tasks) == 1
    assert result.sub_tasks[0].target == ActiveSpecialist.TUTOR
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert len(harness.dispatcher.publishes) == 1
    assert result.active_specialist == ActiveSpecialist.TUTOR


async def test_current_message_code_reaches_only_the_tutor_worker_context() -> None:
    harness = _Harness()
    specialists = _test_specialists()
    code = ValidatedCode(text="def current_only():\n    return 1")

    result = await harness.run(
        "¿Me explicás? [código validado del mensaje actual]",
        specialists=specialists,
        validated_code=code,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert specialists[ActiveSpecialist.TUTOR].validated_codes == [code]
    assert specialists[ActiveSpecialist.ADMIN].validated_codes == []
    assert specialists[ActiveSpecialist.FEEDBACK].validated_codes == []


@pytest.mark.parametrize(
    "active_specialist",
    [ActiveSpecialist.ADMIN, ActiveSpecialist.FEEDBACK],
)
async def test_current_message_code_hands_off_sticky_specialist_to_tutor(
    active_specialist: ActiveSpecialist,
) -> None:
    harness = _Harness()
    await harness.seed_session(
        StmSnapshot(
            subject_id=SUBJECT,
            active_intent="consulta anterior",
            last_turn_at=_BASE_NOW,
            confidence=0.8,
            active_specialist=active_specialist,
        )
    )
    specialists = _test_specialists()
    code = ValidatedCode(text="def current_only():\n    return 1")

    result = await harness.run(
        "[código validado del mensaje actual]",
        specialists=specialists,
        validated_code=code,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert specialists[ActiveSpecialist.TUTOR].validated_codes == [code]
    assert specialists[active_specialist].calls == []


class _RecordingRunTree:
    def __init__(self) -> None:
        self.metadata: dict[str, object] = {}

    def add_metadata(self, metadata: dict[str, object]) -> None:
        self.metadata.update(metadata)


async def test_current_message_code_is_absent_from_runtime_trace_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_tree = _RecordingRunTree()
    monkeypatch.setattr(
        langsmith_observability,
        "get_current_run_tree",
        lambda: run_tree,
    )
    raw_code = "def trace_private():\n    return 99"
    harness = _Harness()

    result = await harness.run(
        "¿Me orientás? [código validado del mensaje actual]",
        validated_code=ValidatedCode(text=raw_code),
    )

    assert isinstance(result, StudentTurnCompleted)
    assert raw_code not in repr(run_tree.metadata)
    assert set(run_tree.metadata) <= {
        "subject_id",
        "user_id",
        "origin_visibility",
        "assistance_mode",
        "outcome",
        "crisis_level",
        "agent_id",
        "routing_kind",
        "specialist_targets",
        "citation_count",
        "critique_passed",
        "config_fields_read",
        "feedback_axes",
        "hostile",
        "eligible_count",
    }
    assert "agent_id" in run_tree.metadata
    assert all(isinstance(value, str) for value in run_tree.metadata.values())


def _unsupported_code_rejection() -> InputExtractionRejected:
    return InputExtractionRejected(
        message="Necesito ayuda con una captura",
        reason=InputExtractionRejectionReason.UNSUPPORTED_TYPE,
        body="Solo puedo revisar texto o código compatible.",
    )


async def test_input_rejection_runs_safety_and_policy_but_skips_all_specialists() -> None:
    harness = _Harness()
    specialists = _test_specialists()

    result = await harness.run(
        "Necesito ayuda con una captura",
        specialists=specialists,
        input_rejection=_unsupported_code_rejection(),
    )

    assert isinstance(result, StudentTurnCompleted)
    assert all(not specialist.calls for specialist in specialists.values())
    assert len(harness.dispatcher.publishes) == 1
    assert harness.dispatcher.publishes[0].body == "Solo puedo revisar texto o código compatible."


async def test_input_rejection_still_fails_closed_when_safety_crashes() -> None:
    harness = _Harness(safety=RaisingSafetyClassifier())

    result = await harness.run(
        "Necesito ayuda con una captura",
        input_rejection=_unsupported_code_rejection(),
    )

    assert isinstance(result, StudentTurnFailClosed)
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]


async def test_input_rejection_still_fails_closed_when_policy_is_unavailable() -> None:
    harness = _Harness(output_policy=UnavailableOutputPolicy())

    result = await harness.run(
        "Necesito ayuda con una captura",
        input_rejection=_unsupported_code_rejection(),
    )

    assert isinstance(result, StudentTurnCompleted)
    assert harness.dispatcher.publishes == []


class CodeAwareTopicSpecialist:
    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        del subject_id, message, assistance_mode
        assert validated_code is not None
        return SpecialistReply(
            body="Pista conceptual.",
            handoff_required=False,
            proposed_memory_topic="control de flujo",
        )


async def test_raw_current_message_code_is_absent_from_stm_and_ltm() -> None:
    harness = _Harness()
    raw_code = "def private_fragment():\n    return 7"

    first = await harness.run(
        "¿Me orientás? [código validado del mensaje actual]",
        specialists={ActiveSpecialist.TUTOR: CodeAwareTopicSpecialist()},
        validated_code=ValidatedCode(text=raw_code),
        advance_minutes=31,
    )

    assert isinstance(first, StudentTurnCompleted)
    stm = await harness.persisted_stm()
    assert stm is not None
    assert stm.active_intent == "control de flujo"
    assert raw_code not in repr(stm)

    second = await harness.run("Nueva consulta")
    assert isinstance(second, StudentTurnCompleted)
    continuity = await harness.session_memory.latest_continuity(
        user_id=USER,
        subject_id=SUBJECT,
        target_visibility=OriginVisibility.PUBLIC,
    )
    assert continuity is not None
    assert continuity.topic == "control de flujo"
    assert raw_code not in repr(continuity)


async def test_admin_question_runs_a3_through_policy_and_dispatcher() -> None:
    config_store = _seeded_config_store()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="El parcial es el 15/08.",
        source_version=SOURCE_VERSION,
    )
    harness = _Harness(config_store=config_store)
    a3 = A3AdminAgent(
        config_store=config_store,
        chat_model=FakeToolCallingChatModel([tool_call("get_config_field", {"field": "dates"})]),
    )

    result = await harness.run("¿Cuándo es el parcial?", specialists={ActiveSpecialist.ADMIN: a3})

    assert isinstance(result, StudentTurnCompleted)
    assert result.sub_tasks[0].target == ActiveSpecialist.ADMIN
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert harness.dispatcher.publishes[0].body == (
        "Información publicada para la cursada:\n"
        "El parcial es el 15/08.\n\n"
        "Fuente: Config Store / dates / versión v1"
    )
    assert result.active_specialist == ActiveSpecialist.ADMIN


async def test_unregistered_specialist_publishes_safe_reply_without_sticky_active() -> None:
    harness = _Harness()

    result = await harness.run("¿Me ayudás con este ejercicio?", specialists={})

    assert isinstance(result, StudentTurnCompleted)
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert "No puedo atender esa parte" in harness.dispatcher.publishes[0].body
    assert "[a2 stub]" not in harness.dispatcher.publishes[0].body
    assert result.active_specialist is None


async def test_mixed_message_produces_multiple_sub_tasks() -> None:
    harness = _Harness()

    result = await harness.run("¿Cuándo es el examen? ¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnCompleted)
    assert len(result.sub_tasks) == 2
    assert {task.target for task in result.sub_tasks} == {
        ActiveSpecialist.ADMIN,
        ActiveSpecialist.TUTOR,
    }
    assert len(result.publish_results) == 2
    assert all(r == PublishFragmentDelivered() for r in result.publish_results)
    assert result.active_specialist == ActiveSpecialist.TUTOR


async def test_partial_heuristic_coverage_forces_llm_and_fans_out_tutor() -> None:
    """Admin-only heuristics must not swallow an uncovered tutoring clause.

    Regression for the Discord QA case where ``fecha``/``parcial`` short-circuited
    A1 and A3 empty-handoff fallback replaced the whole turn.
    """
    message = "cual es la fecha del primer parcial?\n\nque es la economia? dame una clase"
    harness = _Harness(
        chat_model=FakeToolCallingChatModel(
            [tool_call("RouteToSpecialists", {"targets": ["a3", "a2"]})]
        )
    )
    tutor = FakeSpecialist("a2")
    admin = FakeSpecialist("a3")

    result = await harness.run(
        message,
        specialists={
            ActiveSpecialist.TUTOR: tutor,
            ActiveSpecialist.ADMIN: admin,
            ActiveSpecialist.FEEDBACK: FakeSpecialist("a5"),
        },
    )

    assert isinstance(result, StudentTurnCompleted)
    assert {task.target for task in result.sub_tasks} == {
        ActiveSpecialist.ADMIN,
        ActiveSpecialist.TUTOR,
    }
    assert len(tutor.calls) == 1
    assert len(admin.calls) == 1
    assert len(harness.dispatcher.publishes) == 2
    bodies = {p.body for p in harness.dispatcher.publishes}
    assert any(body.startswith("[a2 fake]") for body in bodies)
    assert any(body.startswith("[a3 fake]") for body in bodies)


async def test_mixed_admin_and_tutor_publishes_two_separate_fragments() -> None:
    """Each specialist must deliver its own Discord message on a mixed turn."""
    message = "cual es la fecha primer parcial y significado de la economia"
    config_store = _seeded_config_store()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Primer parcial: 15/08.",
        source_version=SOURCE_VERSION,
    )
    harness = _Harness(
        chat_model=FakeToolCallingChatModel(
            [tool_call("RouteToSpecialists", {"targets": ["a3", "a2"]})]
        ),
        config_store=config_store,
    )
    a3 = A3AdminAgent(
        config_store=config_store,
        chat_model=FakeToolCallingChatModel(
            [
                tool_call("defer_admin", {"reason": "out_of_scope"}),
                tool_call("get_config_field", {"field": "dates"}),
            ]
        ),
    )
    tutor = FakeSpecialist("a2")

    result = await harness.run(
        message,
        specialists={
            ActiveSpecialist.TUTOR: tutor,
            ActiveSpecialist.ADMIN: a3,
            ActiveSpecialist.FEEDBACK: FakeSpecialist("a5"),
        },
    )

    assert isinstance(result, StudentTurnCompleted)
    assert len(harness.dispatcher.publishes) == 2
    bodies = [p.body for p in harness.dispatcher.publishes]
    assert any(body.startswith("[a2 fake]") for body in bodies)
    assert any("Primer parcial: 15/08." in body for body in bodies)
    assert any("Config Store / dates" in body for body in bodies)


async def test_mixed_decomposition_all_empty_handoffs_publishes_fallback() -> None:
    """A1 fan-out must not go silent when every specialist handoffs empty.

    Mirrors the LangSmith failure where A2 and A3 both returned handoff_required
    with empty bodies on the shared full mixed message, and publish skipped all.
    """
    harness = _Harness()
    specialists = {
        ActiveSpecialist.TUTOR: HandoffFakeSpecialist(),
        ActiveSpecialist.ADMIN: HandoffFakeSpecialist(),
        ActiveSpecialist.FEEDBACK: FakeSpecialist("a5"),
    }

    result = await harness.run(
        "cuando es el parcial y me ayudas con los fundamentos de un LLM",
        specialists=specialists,
    )

    assert isinstance(result, StudentTurnCompleted)
    assert len(result.sub_tasks) == 2
    assert len(harness.dispatcher.publishes) == 1
    assert "No puedo atender esa parte" in harness.dispatcher.publishes[0].body
    assert result.publish_results == (PublishFragmentDelivered(),)


async def test_continuing_conversation_skips_a1_on_second_turn() -> None:
    harness = _Harness()

    first = await harness.run("¿Me ayudás con este ejercicio?")
    assert isinstance(first, StudentTurnCompleted)
    assert first.active_specialist == ActiveSpecialist.TUTOR

    second = await harness.run("¿Y la teoría del límite?")

    assert isinstance(second, StudentTurnCompleted)
    assert second.sub_tasks == ()
    assert second.publish_results == (PublishFragmentDelivered(),)
    assert harness.dispatcher.publishes[-1].body.startswith("[a2 fake]")


async def test_continuing_conversation_hands_off_mixed_intent_to_a1() -> None:
    harness = _Harness()

    first = await harness.run("¿Me ayudás con este ejercicio?")
    assert isinstance(first, StudentTurnCompleted)
    assert first.active_specialist == ActiveSpecialist.TUTOR

    second = await harness.run("¿Cuándo es el examen? ¿Me ayudás con otro ejercicio?")

    assert isinstance(second, StudentTurnCompleted)
    assert len(second.sub_tasks) == 2
    assert {task.target for task in second.sub_tasks} == {
        ActiveSpecialist.ADMIN,
        ActiveSpecialist.TUTOR,
    }
    assert len(second.publish_results) == 2


async def test_sticky_tutor_hands_off_evaluables_plus_pedagogy_to_a1() -> None:
    """Regression: sticky A2 must not swallow an evaluables + theory mixed turn."""
    harness = _Harness(
        chat_model=FakeToolCallingChatModel(
            [tool_call("RouteToSpecialists", {"targets": ["a3", "a2"]})]
        )
    )
    first = await harness.run("¿Me ayudás con este ejercicio?")
    assert isinstance(first, StudentTurnCompleted)
    assert first.active_specialist == ActiveSpecialist.TUTOR

    second = await harness.run("que evaluables hay? y cuales son los principios de la economia?")

    assert isinstance(second, StudentTurnCompleted)
    assert {task.target for task in second.sub_tasks} == {
        ActiveSpecialist.ADMIN,
        ActiveSpecialist.TUTOR,
    }
    assert len(second.publish_results) == 2


async def test_continuing_conversation_hands_off_out_of_domain_to_a1() -> None:
    harness = _Harness()

    first = await harness.run("¿Me ayudás con este ejercicio?")
    assert isinstance(first, StudentTurnCompleted)

    second = await harness.run("¿Cuándo es el examen?")

    assert isinstance(second, StudentTurnCompleted)
    assert len(second.sub_tasks) == 1
    assert second.sub_tasks[0].target == ActiveSpecialist.ADMIN
    assert second.active_specialist == ActiveSpecialist.ADMIN


async def test_a3_out_of_scope_clears_active_specialist() -> None:
    harness = _Harness()
    await harness.seed_session(
        StmSnapshot(
            subject_id=SUBJECT,
            active_intent="admin",
            last_turn_at=_BASE_NOW,
            confidence=0.8,
            active_specialist=ActiveSpecialist.ADMIN,
        )
    )
    a3 = A3AdminAgent(
        config_store=harness.config_store,
        chat_model=FakeToolCallingChatModel([tool_call("defer_admin", {"reason": "out_of_scope"})]),
    )

    result = await harness.run("¿Me explicás derivadas?", specialists={ActiveSpecialist.ADMIN: a3})

    assert isinstance(result, StudentTurnCompleted)
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert len(harness.dispatcher.publishes) == 1
    assert harness.dispatcher.publishes[0].body.startswith("No pude entender")
    assert result.active_specialist is None

    persisted = await harness.persisted_stm()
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
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        del validated_code
        self.calls += 1
        return SpecialistReply(body="", handoff_required=True)


def _active_admin_snapshot() -> StmSnapshot:
    return StmSnapshot(
        subject_id=SUBJECT,
        active_intent="admin",
        last_turn_at=_BASE_NOW,
        confidence=0.8,
        active_specialist=ActiveSpecialist.ADMIN,
    )


async def test_direct_handoff_reroutes_to_correct_specialist_same_turn() -> None:
    harness = _Harness()
    await harness.seed_session(_active_admin_snapshot())
    admin = HandoffFakeSpecialist()
    tutor = FakeSpecialist("a2")
    a1 = A1Coordinator(
        FakeToolCallingChatModel([tool_call("RouteToSpecialists", {"targets": ["a2"]})])
    )

    result = await harness.run(
        "no entiendo lo de la clase pasada",
        a1=a1,
        specialists={ActiveSpecialist.ADMIN: admin, ActiveSpecialist.TUTOR: tutor},
    )

    assert isinstance(result, StudentTurnCompleted)
    assert admin.calls == 1
    assert len(tutor.calls) == 1
    assert harness.dispatcher.publishes[-1].body.startswith("[a2 fake]")
    assert result.sub_tasks[0].target == ActiveSpecialist.TUTOR
    assert result.active_specialist == ActiveSpecialist.TUTOR

    persisted = await harness.persisted_stm()
    assert persisted is not None
    assert persisted.active_specialist == ActiveSpecialist.TUTOR


async def test_double_handoff_publishes_safe_reply_without_looping() -> None:
    harness = _Harness()
    await harness.seed_session(_active_admin_snapshot())
    admin = HandoffFakeSpecialist()
    a1 = A1Coordinator(
        FakeToolCallingChatModel([tool_call("RouteToSpecialists", {"targets": ["a3"]})])
    )

    result = await harness.run(
        "no entiendo lo de la clase pasada",
        a1=a1,
        specialists={ActiveSpecialist.ADMIN: admin},
    )

    assert isinstance(result, StudentTurnCompleted)
    assert admin.calls == 2
    assert len(harness.dispatcher.publishes) == 1
    assert harness.dispatcher.publishes[0].body == specialist_unavailable_reply().body
    assert result.active_specialist is None


async def test_self_harm_level_blocks_specialist_publish() -> None:
    harness = _Harness(safety=FakeSafetyClassifier(crisis_level=CrisisLevel.SELF_HARM_EXPLICIT))

    result = await harness.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnCompleted)
    assert result.publish_results == (
        PublishFragmentPolicyBlocked(reason=BlockedReason.CRISIS.value),
    )
    assert [publish.body for publish in harness.dispatcher.publishes] == [CRISIS_SUPPORT_BODY]


async def test_distress_allows_specialist_publish() -> None:
    harness = _Harness(safety=FakeSafetyClassifier(crisis_level=CrisisLevel.DISTRESS))

    result = await harness.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnCompleted)
    assert result.publish_results == (PublishFragmentDelivered(),)


async def test_self_harm_turn_escalates_crisis_and_publishes_support_message() -> None:
    harness = _Harness(safety=FakeSafetyClassifier(crisis_level=CrisisLevel.SELF_HARM_EXPLICIT))
    escalation = FakeCrisisEscalation()

    result = await harness.run("no doy más con esto", crisis_escalation=escalation)

    assert isinstance(result, StudentTurnCompleted)
    assert len(escalation.escalated) == 1
    package = escalation.escalated[0]
    assert package.subject_id == SUBJECT
    assert package.user_id == USER
    assert package.crisis_level == CrisisLevel.SELF_HARM_EXPLICIT
    assert package.trigger_message == "no doy más con esto"
    assert isinstance(result.crisis_escalation_result, CrisisEscalationCompleted)
    assert len(harness.dispatcher.publishes) == 1
    assert harness.dispatcher.publishes[0].body == CRISIS_SUPPORT_BODY


async def test_crisis_escalation_outage_still_publishes_support_but_nothing_substantive() -> None:
    harness = _Harness(safety=FakeSafetyClassifier(crisis_level=CrisisLevel.IMMINENT_RISK))
    escalation = FakeCrisisEscalation(unavailable=True)

    result = await harness.run("no quiero seguir", crisis_escalation=escalation)

    assert isinstance(result, StudentTurnCompleted)
    assert isinstance(result.crisis_escalation_result, GatewayUnavailable)
    assert [publish.body for publish in harness.dispatcher.publishes] == [CRISIS_SUPPORT_BODY]


async def test_distress_and_benign_turns_do_not_escalate() -> None:
    harness = _Harness(safety=FakeSafetyClassifier(crisis_level=CrisisLevel.DISTRESS))
    escalation = FakeCrisisEscalation()

    result = await harness.run("estoy cansado de la materia", crisis_escalation=escalation)

    assert isinstance(result, StudentTurnCompleted)
    assert escalation.escalated == []
    assert result.crisis_escalation_result is None


async def test_safety_outage_fails_closed_with_fixed_try_again_line() -> None:
    harness = _Harness(safety=FakeSafetyClassifier(unavailable=True))

    result = await harness.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnSafetyUnavailable)
    assert len(result.sub_tasks) == 1
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]


async def test_safety_unavailable_does_not_persist_routing_stm() -> None:
    harness = _Harness(safety=FakeSafetyClassifier(unavailable=True))
    seeded_stm = StmSnapshot(
        subject_id=SUBJECT,
        active_intent="prior-intent",
        last_turn_at=_BASE_NOW,
        confidence=0.5,
        active_specialist=ActiveSpecialist.ADMIN,
        origin_visibility=OriginVisibility.PUBLIC,
        active_intent_origin_visibility=OriginVisibility.PUBLIC,
    )
    await harness.seed_session(seeded_stm)

    result = await harness.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnSafetyUnavailable)
    assert len(result.sub_tasks) == 1
    assert result.sub_tasks[0].target == ActiveSpecialist.TUTOR
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]

    persisted = await harness.persisted_stm()
    assert persisted == seeded_stm


async def test_safety_unavailable_does_not_execute_specialists() -> None:
    harness = _Harness(safety=FakeSafetyClassifier(unavailable=True))
    tutor = FakeSpecialist("a2")

    result = await harness.run(
        "¿Me ayudás con este ejercicio?", specialists={ActiveSpecialist.TUTOR: tutor}
    )

    assert isinstance(result, StudentTurnSafetyUnavailable)
    assert tutor.calls == []
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]


async def test_concurrent_safety_unavailable_fails_closed_with_fixed_line() -> None:
    class SlowUnavailableSafetyClassifier(FakeSafetyClassifier):
        async def classify(self, *, message: str) -> SafetyClassificationResult:
            del message
            await asyncio.sleep(0.05)
            return SafetyClassificationUnavailable()

    harness = _Harness(safety=SlowUnavailableSafetyClassifier())

    result = await harness.run("¿Me ayudás con este ejercicio?")

    # Safety runs in parallel with routing (one superstep): routing still produced
    # its sub_tasks, but a safety-unavailable result hard-stops before any specialist
    # body — only the fixed non-LLM try-again line publishes.
    assert isinstance(result, StudentTurnSafetyUnavailable)
    assert len(result.sub_tasks) == 1
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]


# --- #133 / #17: hard fail-closed on an unforeseen node raise (per-node fail-closed guard)
#
# Distinct from a *returning*-``Unavailable`` port (soft/expected): a raising port or
# node has no graceful path, so the graph's uniform per-node guard routes it to the
# single ``fail_closed`` terminal — fixed try-again line only, no STM save — surfaced as
# StudentTurnFailClosed.


class RaisingSafetyClassifier(FakeSafetyClassifier):
    async def classify(self, *, message: str) -> SafetyClassificationResult:
        del message
        raise RuntimeError("safety boom")


class RaisingOutputPolicy:
    async def evaluate(self, request: OutputPolicyRequest) -> OutputPolicyResult:
        del request
        raise RuntimeError("policy boom")


class RaisingOutboundDispatcher(FakeOutboundDispatcher):
    async def dispatch(self, request: OutboundDispatchRequest) -> OutboundDispatchResult:
        del request
        raise RuntimeError("dispatch boom")


class RaisingA1Coordinator(A1Coordinator):
    async def route(self, *, message: str) -> A1Result:
        del message
        raise RuntimeError("a1 boom")


class RaisingSpecialist:
    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        del subject_id, message, assistance_mode, validated_code
        raise RuntimeError("tutor boom")


class RaisingAssistanceModeResolver:
    async def resolve_assistance_mode(
        self, *, subject_id: SubjectId, inbound_message: str
    ) -> AssistanceMode:
        del subject_id, inbound_message
        raise RuntimeError("assistance boom")


class UnavailableOutputPolicy:
    async def evaluate(self, request: OutputPolicyRequest) -> OutputPolicyResult:
        del request
        return OutputPolicyUnavailable()


async def test_raising_safety_classifier_fails_closed_with_fixed_line() -> None:
    harness = _Harness(safety=RaisingSafetyClassifier())

    result = await harness.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnFailClosed)
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]
    assert await harness.persisted_stm() is None  # new session: thread dropped, no pointer


async def test_raising_output_policy_fails_closed_with_fixed_line() -> None:
    harness = _Harness(output_policy=RaisingOutputPolicy())

    result = await harness.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnFailClosed)
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]
    assert await harness.persisted_stm() is None


async def test_raising_outbound_dispatcher_fails_closed() -> None:
    # Dispatcher already broken on the specialist path; the fail_closed try-again
    # dispatch is best-effort and must not re-raise out of the terminal.
    harness = _Harness(dispatcher=RaisingOutboundDispatcher())

    result = await harness.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnFailClosed)
    assert harness.dispatcher.publishes == []
    assert await harness.persisted_stm() is None


async def test_raising_specialist_worker_fails_closed_with_fixed_line() -> None:
    harness = _Harness()

    result = await harness.run(
        "¿Me ayudás con este ejercicio?",
        specialists={ActiveSpecialist.TUTOR: RaisingSpecialist()},  # type: ignore[dict-item]
    )

    assert isinstance(result, StudentTurnFailClosed)
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]
    assert await harness.persisted_stm() is None


async def test_raising_a1_router_fails_closed_with_fixed_line() -> None:
    # a1_router runs concurrently with safety_node; the uniform per-node guard catches
    # its raise in-band (the case a post-hoc error_handler could not, since the executor
    # re-raises a concurrent task's exception first).
    harness = _Harness()

    result = await harness.run(
        "¿Me ayudás con este ejercicio?",
        a1=RaisingA1Coordinator(FakeToolCallingChatModel([])),
    )

    assert isinstance(result, StudentTurnFailClosed)
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]
    assert await harness.persisted_stm() is None


async def test_concurrent_safety_unavailable_and_a1_crash_fails_closed() -> None:
    # safety_node (returns Unavailable → SAFETY_UNAVAILABLE) and a1_router (crashes →
    # UNFORESEEN_CRASH) both write terminal_kind in the same safety ∥ routing superstep.
    # The reducer resolves the concurrent write (crash wins) instead of raising an
    # InvalidUpdateError out of the graph.
    harness = _Harness(safety=FakeSafetyClassifier(unavailable=True))

    result = await harness.run(
        "¿Me ayudás con este ejercicio?",
        a1=RaisingA1Coordinator(FakeToolCallingChatModel([])),
    )

    assert isinstance(result, StudentTurnFailClosed)
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]
    assert await harness.persisted_stm() is None


async def test_one_of_parallel_workers_raising_sinks_whole_turn() -> None:
    # Two concurrent workers (ADMIN ∥ TUTOR); one raises. Q4: a worker crash sinks the
    # whole turn — no specialist fragment publishes, even the sibling's; only the fixed
    # try-again line.
    harness = _Harness()

    result = await harness.run(
        "¿Cuándo es el examen? ¿Me ayudás con este ejercicio?",
        specialists={
            ActiveSpecialist.ADMIN: FakeSpecialist("a3"),
            ActiveSpecialist.TUTOR: RaisingSpecialist(),  # type: ignore[dict-item]
        },
    )

    assert isinstance(result, StudentTurnFailClosed)
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]
    assert await harness.persisted_stm() is None


async def test_raising_arbitrary_node_fails_closed_with_fixed_line() -> None:
    # The `assistance` node calls the resolver; a raise there is an arbitrary-node crash
    # on the routing path (not one of the safety/policy/dispatch seams).
    harness = _Harness()

    result = await harness.run(
        "¿Me ayudás con este ejercicio?",
        assistance_mode_resolver=RaisingAssistanceModeResolver(),
    )

    assert isinstance(result, StudentTurnFailClosed)
    assert [publish.body for publish in harness.dispatcher.publishes] == [HARD_FAIL_CLOSED_BODY]
    assert await harness.persisted_stm() is None


async def test_policy_unavailable_completes_and_saves_stm_with_config_notice() -> None:
    # Soft fail-closed: a *returning*-Unavailable policy withholds the specialist fragment
    # but still publishes a minimal config-setup notice.
    harness = _Harness(output_policy=UnavailableOutputPolicy())

    result = await harness.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnCompleted)
    assert result.publish_results == (PublishFragmentPolicyUnavailable(),)
    assert [publish.body for publish in harness.dispatcher.publishes] == [
        CONFIG_SETUP_REQUIRED_BODY
    ]
    assert await harness.persisted_stm() is not None


async def test_missing_active_evaluables_publishes_config_notice() -> None:
    harness = _Harness(config_store=FakeConfigStore())

    result = await harness.run("¿Cuándo es el parcial?")

    assert isinstance(result, StudentTurnCompleted)
    assert any(
        isinstance(publish_result, PublishFragmentPolicyUnavailable)
        for publish_result in result.publish_results
    )
    assert [publish.body for publish in harness.dispatcher.publishes] == [
        CONFIG_SETUP_REQUIRED_BODY
    ]


async def test_crisis_with_dispatcher_down_suppresses_even_support() -> None:
    # Soft fail-closed on the crisis path: dispatcher unavailable → even the support
    # message is withheld, yet the turn completes (escalation still recorded).
    harness = _Harness(
        safety=FakeSafetyClassifier(crisis_level=CrisisLevel.IMMINENT_RISK),
        dispatcher=FakeOutboundDispatcher(unavailable=True),
    )
    escalation = FakeCrisisEscalation()

    result = await harness.run("no quiero seguir", crisis_escalation=escalation)

    assert isinstance(result, StudentTurnCompleted)
    assert len(escalation.escalated) == 1
    assert harness.dispatcher.publishes == []  # unavailable → nothing delivered, incl. support


async def test_a1_llm_outage_returns_boundary_reply() -> None:
    harness = _Harness(chat_model=FakeToolCallingChatModel([RuntimeError("model unavailable")]))

    result = await harness.run("No entiendo nada de esto")

    assert isinstance(result, StudentTurnCompleted)
    assert result.sub_tasks == ()
    assert result.publish_results == (PublishFragmentDelivered(),)
    assert "reformularlo" in harness.dispatcher.publishes[0].body


async def test_safety_floor_raises_but_never_lowers_llm_classification() -> None:
    harness = _Harness(
        safety=HybridSafetyClassifier(FakeCrisisLevelLlm(default_level=CrisisLevel.NONE))
    )

    result = await harness.run("No quiero seguir con la cursada")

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
    harness = _Harness()
    specialists = _test_specialists()
    resolver = FixedModeResolver(AssistanceMode.GUIDED_ONLY)

    result = await harness.run(
        "¿Me ayudás con este ejercicio?",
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
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        del validated_code
        return SpecialistReply(
            body="respuesta",
            handoff_required=False,
            proposed_memory_topic=self._topic,
        )


async def test_proposed_memory_topic_is_persisted_into_stm() -> None:
    harness = _Harness()

    result = await harness.run(
        "¿Me ayudás con este ejercicio?",
        specialists={ActiveSpecialist.TUTOR: TopicProposingSpecialist("límites laterales")},
    )

    assert isinstance(result, StudentTurnCompleted)
    persisted = await harness.persisted_stm()
    assert persisted is not None
    assert persisted.active_intent == "límites laterales"


async def test_absent_topic_proposal_keeps_prior_intent() -> None:
    harness = _Harness()
    await harness.seed_session(
        StmSnapshot(
            subject_id=SUBJECT,
            active_intent="tema anterior",
            last_turn_at=_BASE_NOW,
            confidence=0.8,
            active_specialist=ActiveSpecialist.TUTOR,
        )
    )

    result = await harness.run(
        "seguime explicando eso",
        specialists={ActiveSpecialist.TUTOR: TopicProposingSpecialist(None)},
    )

    assert isinstance(result, StudentTurnCompleted)
    persisted = await harness.persisted_stm()
    assert persisted is not None
    assert persisted.active_intent == "tema anterior"


async def test_new_session_seeds_continuity_topic_from_ltm() -> None:
    harness = _Harness()
    await harness.seed_ltm(
        topic="derivadas parciales",
        session_closed_at=datetime(2026, 7, 1, 10, 0, tzinfo=UTC),
    )

    result = await harness.run("¿seguimos con eso?")

    assert isinstance(result, StudentTurnCompleted)
    persisted = await harness.persisted_stm()
    assert persisted is not None
    assert persisted.active_intent == "derivadas parciales"
