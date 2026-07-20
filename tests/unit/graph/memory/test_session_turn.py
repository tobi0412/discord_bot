"""Session-lifecycle tests for SessionTurnRunner (reuse / close / orphan / unresolved)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.config_update import ConfigStoreField
from discord_bot.domain.models import (
    AssistanceMode,
    DiscordChannelId,
    DiscordSurface,
    OriginVisibility,
    ParticipantRole,
    SourceVersion,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.domain.turn import (
    ActiveSpecialist,
    ChannelMetadata,
    SpecialistReply,
    StmSnapshot,
    TurnContext,
    ValidatedCode,
)
from discord_bot.graph.agents.a1_coordinator import A1Coordinator
from discord_bot.graph.memory.session_lifecycle import SessionLifecycle
from discord_bot.graph.memory.session_memory import SessionMemory, SessionPointer
from discord_bot.graph.memory.session_turn import (
    SessionTurnRunner,
    StudentTurnCompleted,
    StudentTurnSafetyUnavailable,
    StudentTurnSubjectUnresolved,
)
from discord_bot.graph.pipeline.turn_graph import build_turn_graph
from discord_bot.infrastructure.output_policy import ConfigStoreOutputPolicy
from tests.fakes.chat_model import FakeToolCallingChatModel
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher
from tests.fakes.safety_classifier import FakeSafetyClassifier
from tests.unit.graph.memory._helpers import write_stm_checkpoint

SUBJECT = SubjectId("algebra")
USER = UserId("student-1")
SOURCE_VERSION = SourceVersion("v1")
PUBLIC_TARGET = PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC)
DM_TARGET = PublishTarget.dm()
_BASE_NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)


class _TopicSpecialist:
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
            body=f"[a2] {message}", handoff_required=False, proposed_memory_topic=self._topic
        )


def _ctx(
    *,
    message: str,
    subject_id: SubjectId | None = SUBJECT,
    origin_visibility: OriginVisibility = OriginVisibility.PUBLIC,
) -> TurnContext:
    return TurnContext(
        subject_id=subject_id,
        user_id=USER,
        message=message,
        origin_visibility=origin_visibility,
        role=ParticipantRole.STUDENT,
        channel=ChannelMetadata(
            discord_surface=(
                DiscordSurface.STUDENT_PUBLIC
                if origin_visibility == OriginVisibility.PUBLIC
                else None
            ),
            channel_id=DiscordChannelId("1"),
            guild_id=None,
        ),
        validated_code=None,
        stm=None,
    )


class _Fixture:
    def __init__(
        self,
        *,
        safety: FakeSafetyClassifier | None = None,
        topic: str | None = "límites",
    ) -> None:
        config_store = FakeConfigStore()
        config_store.seed_field(
            subject_id=SUBJECT,
            field=ConfigStoreField.ACTIVE_EVALUABLES,
            value=(),
            source_version=SOURCE_VERSION,
        )
        self.dispatcher = FakeOutboundDispatcher()
        self.saver = InMemorySaver()
        self.session_memory = SessionMemory(store=InMemoryStore(), saver=self.saver)
        self.graph = build_turn_graph(self.saver)
        self.safety: FakeSafetyClassifier = safety or FakeSafetyClassifier()
        self.a1 = A1Coordinator(FakeToolCallingChatModel([]))
        self.policy = ConfigStoreOutputPolicy(config_store)
        self.topic = topic
        self.clock = [_BASE_NOW]

    async def run(
        self,
        message: str,
        *,
        subject_id: SubjectId | None = SUBJECT,
        origin_visibility: OriginVisibility = OriginVisibility.PUBLIC,
    ) -> object:
        runner = SessionTurnRunner(
            graph=self.graph,
            session_memory=self.session_memory,
            session_lifecycle=SessionLifecycle(
                session_memory=self.session_memory, now=lambda: self.clock[0]
            ),
            safety_classifier=self.safety,
            a1=self.a1,
            output_policy=self.policy,
            outbound_dispatcher=self.dispatcher,
            specialists={ActiveSpecialist.TUTOR: _TopicSpecialist(self.topic)},
            now=lambda: self.clock[0],
        )
        return await runner(
            turn_context=_ctx(
                message=message,
                subject_id=subject_id,
                origin_visibility=origin_visibility,
            ),
            publish_target=(
                PUBLIC_TARGET if origin_visibility == OriginVisibility.PUBLIC else DM_TARGET
            ),
            content_origin_visibility=origin_visibility,
        )

    def advance(self, minutes: int) -> None:
        self.clock[0] = self.clock[0] + timedelta(minutes=minutes)


async def test_new_session_writes_pointer_with_token_intent_and_origin() -> None:
    fx = _Fixture()

    result = await fx.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnCompleted)
    pointer = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert pointer is not None
    assert pointer.session_token == _BASE_NOW.isoformat()
    assert pointer.last_turn_at == _BASE_NOW
    assert pointer.active_intent == "límites"
    assert pointer.origin_visibility == OriginVisibility.PUBLIC


async def test_reuse_within_window_keeps_thread_and_persists_stm() -> None:
    fx = _Fixture()
    await fx.run("¿Me ayudás con este ejercicio?")
    first = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert first is not None

    fx.advance(10)
    await fx.run("¿y la teoría del límite?")

    second = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert second is not None
    assert second.session_token == first.session_token
    assert second.last_turn_at == _BASE_NOW + timedelta(minutes=10)
    stm = await fx.session_memory.read_stm(
        user_id=USER, subject_id=SUBJECT, session_token=second.session_token
    )
    assert stm is not None
    assert stm.active_specialist == ActiveSpecialist.TUTOR


async def test_close_after_timeout_opens_new_session_writes_fact_and_deletes_thread() -> None:
    fx = _Fixture(topic="límites")
    await fx.run("¿Me ayudás con este ejercicio?")
    first = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert first is not None
    old_token = first.session_token
    assert (
        await fx.session_memory.latest_topic(
            user_id=USER,
            subject_id=SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        is None
    )

    fx.advance(45)  # beyond the 30-minute window
    await fx.run("¿Me ayudás con otro ejercicio?")

    # the closed session left a topic-only LTM fact for continuity
    assert (
        await fx.session_memory.latest_topic(
            user_id=USER,
            subject_id=SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        == "límites"
    )
    # a fresh session opened under a new token
    new = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert new is not None
    assert new.session_token == (_BASE_NOW + timedelta(minutes=45)).isoformat()
    assert new.session_token != old_token
    # the old thread was deleted (no orphan)
    assert (
        await fx.session_memory.read_stm(user_id=USER, subject_id=SUBJECT, session_token=old_token)
        is None
    )


async def test_subject_unresolved_runs_no_turn_and_writes_no_pointer() -> None:
    fx = _Fixture()

    result = await fx.run("hola", subject_id=None)

    assert isinstance(result, StudentTurnSubjectUnresolved)
    assert fx.dispatcher.publishes == []
    assert await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT) is None


async def test_safety_unavailable_on_new_session_leaves_no_pointer_and_no_orphan() -> None:
    fx = _Fixture(safety=FakeSafetyClassifier(unavailable=True))

    result = await fx.run("¿Me ayudás con este ejercicio?")

    assert isinstance(result, StudentTurnSafetyUnavailable)
    assert await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT) is None
    # the just-minted checkpoint thread must be deleted, else #131's sweep never reaps it
    assert (
        await fx.session_memory.read_stm(
            user_id=USER, subject_id=SUBJECT, session_token=_BASE_NOW.isoformat()
        )
        is None
    )


async def test_safety_unavailable_on_reused_session_leaves_pointer_intact() -> None:
    fx = _Fixture()
    await fx.run("¿Me ayudás con este ejercicio?")
    before = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)

    fx.advance(5)
    fx.safety = FakeSafetyClassifier(unavailable=True)
    result = await fx.run("¿y la teoría del límite?")

    assert isinstance(result, StudentTurnSafetyUnavailable)
    after = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert after == before


async def test_public_turn_drops_dm_topic_from_reused_session() -> None:
    fx = _Fixture(topic="consulta privada")
    await fx.run("¿Me ayudás con este ejercicio?", origin_visibility=OriginVisibility.DM)

    fx.advance(5)
    fx.topic = None
    await fx.run("hola")

    pointer = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert pointer is not None
    assert pointer.active_intent is None
    stm = await fx.session_memory.read_stm(
        user_id=USER,
        subject_id=SUBJECT,
        session_token=pointer.session_token,
    )
    assert stm is not None
    assert stm.active_specialist is None


async def test_public_session_does_not_seed_dm_topic_from_ltm() -> None:
    fx = _Fixture(topic="consulta privada")
    await fx.run("¿Me ayudás con este ejercicio?", origin_visibility=OriginVisibility.DM)

    fx.advance(45)
    fx.topic = None
    await fx.run("¿Me ayudás con otro ejercicio?")

    pointer = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert pointer is not None
    assert pointer.active_intent is None


async def test_dm_turn_does_not_relabel_retained_public_topic_as_private() -> None:
    fx = _Fixture(topic="tema público")
    await fx.run("¿Me ayudás con este ejercicio?")

    fx.advance(5)
    fx.topic = None
    await fx.run("¿y la teoría del límite?", origin_visibility=OriginVisibility.DM)

    pointer = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert pointer is not None
    assert pointer.active_intent == "tema público"
    assert pointer.origin_visibility == OriginVisibility.PUBLIC


async def test_public_turn_drops_dm_specialist_even_without_a_topic() -> None:
    fx = _Fixture(topic=None)
    await fx.run("¿Me ayudás con este ejercicio?", origin_visibility=OriginVisibility.DM)

    fx.advance(5)
    await fx.run("hola")

    pointer = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert pointer is not None
    stm = await fx.session_memory.read_stm(
        user_id=USER,
        subject_id=SUBJECT,
        session_token=pointer.session_token,
    )
    assert stm is not None
    assert stm.active_specialist is None


async def test_checkpoint_visibility_wins_over_a_stale_pointer() -> None:
    fx = _Fixture(topic=None)
    token = "existing"
    await write_stm_checkpoint(
        fx.saver,
        user_id=USER,
        subject_id=SUBJECT,
        session_token=token,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="consulta privada",
            last_turn_at=_BASE_NOW,
            confidence=0.8,
            active_specialist=ActiveSpecialist.TUTOR,
            origin_visibility=OriginVisibility.DM,
            active_intent_origin_visibility=OriginVisibility.DM,
        ),
    )
    await fx.session_memory.put_pointer(
        user_id=USER,
        subject_id=SUBJECT,
        pointer=SessionPointer(
            session_token=token,
            last_turn_at=_BASE_NOW,
            active_intent="tema público anterior",
            origin_visibility=OriginVisibility.PUBLIC,
        ),
    )

    fx.advance(5)
    await fx.run("hola")

    pointer = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert pointer is not None
    assert pointer.active_intent is None


async def test_legacy_checkpoint_falls_back_to_private_pointer_visibility() -> None:
    fx = _Fixture(topic=None)
    token = "legacy"
    await write_stm_checkpoint(
        fx.saver,
        user_id=USER,
        subject_id=SUBJECT,
        session_token=token,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="consulta privada",
            last_turn_at=_BASE_NOW,
            confidence=0.8,
            active_specialist=ActiveSpecialist.TUTOR,
        ),
    )
    await fx.session_memory.put_pointer(
        user_id=USER,
        subject_id=SUBJECT,
        pointer=SessionPointer(
            session_token=token,
            last_turn_at=_BASE_NOW,
            active_intent="consulta privada",
            origin_visibility=OriginVisibility.DM,
        ),
    )

    fx.advance(5)
    await fx.run("hola")

    pointer = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert pointer is not None
    assert pointer.active_intent is None


async def test_checkpoint_last_turn_prevents_closing_from_a_stale_pointer() -> None:
    fx = _Fixture(topic=None)
    token = "recent-checkpoint"
    checkpoint_time = _BASE_NOW + timedelta(minutes=20)
    await write_stm_checkpoint(
        fx.saver,
        user_id=USER,
        subject_id=SUBJECT,
        session_token=token,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="tema vigente",
            last_turn_at=checkpoint_time,
            confidence=None,
            active_specialist=None,
            origin_visibility=OriginVisibility.PUBLIC,
            active_intent_origin_visibility=OriginVisibility.PUBLIC,
        ),
    )
    await fx.session_memory.put_pointer(
        user_id=USER,
        subject_id=SUBJECT,
        pointer=SessionPointer(
            session_token=token,
            last_turn_at=_BASE_NOW,
            active_intent="tema viejo",
            origin_visibility=OriginVisibility.PUBLIC,
        ),
    )

    fx.advance(45)
    await fx.run("hola")

    pointer = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert pointer is not None
    assert pointer.session_token == token
    assert (
        await fx.session_memory.latest_topic(
            user_id=USER,
            subject_id=SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        is None
    )


async def test_timeout_close_writes_checkpoint_topic_not_stale_pointer_topic() -> None:
    fx = _Fixture(topic=None)
    token = "expired-checkpoint"
    await write_stm_checkpoint(
        fx.saver,
        user_id=USER,
        subject_id=SUBJECT,
        session_token=token,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="tema autoritativo",
            last_turn_at=_BASE_NOW,
            confidence=None,
            active_specialist=None,
            origin_visibility=OriginVisibility.PUBLIC,
            active_intent_origin_visibility=OriginVisibility.PUBLIC,
        ),
    )
    await fx.session_memory.put_pointer(
        user_id=USER,
        subject_id=SUBJECT,
        pointer=SessionPointer(
            session_token=token,
            last_turn_at=_BASE_NOW,
            active_intent="tema obsoleto",
            origin_visibility=OriginVisibility.PUBLIC,
        ),
    )

    fx.advance(45)
    await fx.run("hola")

    assert (
        await fx.session_memory.latest_topic(
            user_id=USER,
            subject_id=SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        == "tema autoritativo"
    )


async def test_safety_failure_does_not_persist_public_view_over_dm_stm() -> None:
    fx = _Fixture(topic="consulta privada")
    await fx.run("¿Me ayudás con este ejercicio?", origin_visibility=OriginVisibility.DM)
    pointer = await fx.session_memory.get_pointer(user_id=USER, subject_id=SUBJECT)
    assert pointer is not None

    fx.advance(5)
    fx.safety = FakeSafetyClassifier(unavailable=True)
    result = await fx.run("¿y la teoría del límite?")

    assert isinstance(result, StudentTurnSafetyUnavailable)
    stm = await fx.session_memory.read_stm(
        user_id=USER,
        subject_id=SUBJECT,
        session_token=pointer.session_token,
    )
    assert stm is not None
    assert stm.active_intent == "consulta privada"
    assert stm.active_specialist == ActiveSpecialist.TUTOR
    assert stm.active_intent_origin_visibility == OriginVisibility.DM
