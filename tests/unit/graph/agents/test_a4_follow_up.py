"""Behavior tests for the A4 follow-up agent."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from langchain_core.messages import AIMessage
from langgraph.graph import END, START
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.crisis import CrisisCase
from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisLevel,
    DiscordChannelId,
    DiscordRoleId,
    FollowUpOpportunity,
    FollowUpPreferences,
    GuildId,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.graph.agents.a4_follow_up import A4FollowUpAgent, build_a4_graph
from tests.fakes.chat_model import FakeChatModel
from tests.fakes.crisis_case_store import FakeCrisisCaseStore
from tests.fakes.follow_up import FakeFollowUpStore
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher

SUBJECT = SubjectId("algebra")
STUDENT = UserId("student-1")
NOW = datetime(2026, 7, 8, 15, 0, tzinfo=UTC)


def test_a4_graph_has_visible_linear_shape() -> None:
    graph = build_a4_graph().get_graph()

    assert set(graph.nodes) == {
        START,
        "a4_eligibility",
        "a4_draft",
        "a4_attach_opt_out",
        "a4_dispatch",
        END,
    }
    assert {(edge.source, edge.target) for edge in graph.edges} == {
        (START, "a4_eligibility"),
        ("a4_eligibility", "a4_draft"),
        ("a4_draft", "a4_attach_opt_out"),
        ("a4_attach_opt_out", "a4_dispatch"),
        ("a4_dispatch", END),
    }


def _registration(
    *,
    quiet_start: time = time(2, 0),
    quiet_end: time = time(10, 0),
) -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=SUBJECT,
        display_name=SubjectDisplayName("Algebra"),
        guild_id=GuildId("guild-1"),
        student_public_channel_id=DiscordChannelId("100"),
        teacher_material_channel_id=DiscordChannelId("101"),
        teacher_digest_channel_id=DiscordChannelId("102"),
        teacher_crisis_channel_id=DiscordChannelId("103"),
        student_role_id=DiscordRoleId("student-role"),
        teacher_role_id=DiscordRoleId("teacher-role"),
        assistant_role_id=DiscordRoleId("assistant-role"),
        course_timezone="America/Argentina/Buenos_Aires",
        quiet_hours_start=quiet_start,
        quiet_hours_end=quiet_end,
        digest_day=0,
        digest_hour=14,
    )


def _opportunity(
    *,
    days_ago: int = 3,
    topic: str | None = "límites",
    subject_id: SubjectId = SUBJECT,
) -> FollowUpOpportunity:
    return FollowUpOpportunity(
        user_id=STUDENT,
        subject_id=subject_id,
        topic=topic,
        session_closed_at=NOW - timedelta(days=days_ago),
    )


def _agent(
    *,
    opportunities: tuple[FollowUpOpportunity, ...],
    store: FakeFollowUpStore | None = None,
    crisis_store: FakeCrisisCaseStore | None = None,
    chat_model: FakeChatModel | None = None,
    now: datetime = NOW,
) -> tuple[A4FollowUpAgent, FakeFollowUpStore, FakeOutboundDispatcher]:
    memory_store = InMemoryStore()
    for index, opportunity in enumerate(opportunities):
        memory_store.put(
            ("ltm", str(opportunity.subject_id), str(opportunity.user_id)),
            f"session-{index}",
            {
                "topic": opportunity.topic,
                "session_closed_at": opportunity.session_closed_at.isoformat(),
                "origin_visibility": "public",
            },
        )
    follow_up_store = store or FakeFollowUpStore()
    dispatcher = FakeOutboundDispatcher()
    agent = A4FollowUpAgent(
        store=memory_store,
        follow_up_store=follow_up_store,
        crisis_case_store=crisis_store or FakeCrisisCaseStore(),
        outbound_dispatcher=dispatcher,
        chat_model=chat_model,
        now=lambda: now,
    )
    return agent, follow_up_store, dispatcher


async def _opt_in(store: FakeFollowUpStore) -> None:
    await store.set_follow_up(
        user_id=STUDENT, subject_id=SUBJECT, enabled=True, dm_contactable=True
    )


class _Clock:
    """Mutable clock so a single agent can run cycles at advancing times."""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now


def _agent_with_store(
    *,
    opportunities: tuple[FollowUpOpportunity, ...],
    clock: _Clock,
    contact_interval: timedelta,
) -> tuple[A4FollowUpAgent, FakeFollowUpStore, FakeOutboundDispatcher, InMemoryStore]:
    """Like ``_agent`` but exposes the Store and drives an explicit clock/interval.

    Kept regime-independent: an explicit ``contact_interval`` means these tests do
    not depend on the module cooldown default (which the temp-testing edits shrink).
    """
    memory_store = InMemoryStore()
    for index, opportunity in enumerate(opportunities):
        memory_store.put(
            ("ltm", str(opportunity.subject_id), str(opportunity.user_id)),
            f"session-{index}",
            {
                "topic": opportunity.topic,
                "session_closed_at": opportunity.session_closed_at.isoformat(),
                "origin_visibility": "public",
            },
        )
    follow_up_store = FakeFollowUpStore()
    dispatcher = FakeOutboundDispatcher()
    agent = A4FollowUpAgent(
        store=memory_store,
        follow_up_store=follow_up_store,
        crisis_case_store=FakeCrisisCaseStore(),
        outbound_dispatcher=dispatcher,
        chat_model=None,
        now=clock,
        contact_interval=contact_interval,
    )
    return agent, follow_up_store, dispatcher, memory_store


class OptOutAfterEligibilityStore(FakeFollowUpStore):
    """Simulate an opt-out after selection but before the dispatch node."""

    def __init__(self) -> None:
        super().__init__()
        self._armed = False

    def arm(self) -> None:
        self._armed = True

    async def get_preferences(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> FollowUpPreferences:
        preferences = await super().get_preferences(user_id=user_id, subject_id=subject_id)
        if self._armed:
            self._armed = False
            await self.set_follow_up(
                user_id=user_id,
                subject_id=subject_id,
                enabled=False,
                dm_contactable=True,
            )
        return preferences


async def test_opted_in_student_gets_one_soft_dm_with_opt_out_note() -> None:
    agent, store, dispatcher = _agent(opportunities=(_opportunity(),))
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 1
    assert len(dispatcher.publishes) == 1
    publish = dispatcher.publishes[0]
    assert publish.publish_target.discord_surface is None
    assert publish.publish_target.channel_id is None
    assert publish.user_id == STUDENT
    assert "límites" in publish.body
    assert "/seguimiento-desactivar" in publish.body
    prefs = await store.get_preferences(user_id=STUDENT, subject_id=SUBJECT)
    assert prefs.last_contact_at == NOW


async def test_no_dm_without_explicit_opt_in() -> None:
    agent, _, dispatcher = _agent(opportunities=(_opportunity(),))

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 0
    assert dispatcher.publishes == []


async def test_opt_out_stops_contact() -> None:
    agent, store, dispatcher = _agent(opportunities=(_opportunity(),))
    await _opt_in(store)
    await store.set_follow_up(
        user_id=STUDENT, subject_id=SUBJECT, enabled=False, dm_contactable=True
    )

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 0
    assert dispatcher.publishes == []


async def test_opt_out_after_eligibility_is_rechecked_before_dispatch() -> None:
    store = OptOutAfterEligibilityStore()
    agent, _, dispatcher = _agent(opportunities=(_opportunity(),), store=store)
    await _opt_in(store)
    store.arm()

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 0
    assert dispatcher.publishes == []


async def test_active_crisis_case_suppresses_follow_up() -> None:
    crisis_store = FakeCrisisCaseStore()
    crisis_store.seed_active_case(
        CrisisCase(
            case_id=CrisisCaseId("case-1"),
            user_id=STUDENT,
            subject_id=SUBJECT,
            crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
            opened_at=NOW - timedelta(days=1),
        )
    )
    agent, store, dispatcher = _agent(opportunities=(_opportunity(),), crisis_store=crisis_store)
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 0
    assert dispatcher.publishes == []


async def test_active_safety_hold_suppresses_follow_up_after_case_closure() -> None:
    crisis_store = FakeCrisisCaseStore()
    crisis_store.seed_safety_hold(
        user_id=STUDENT,
        subject_id=SUBJECT,
        safety_hold_until=NOW + timedelta(days=1),
    )
    agent, store, dispatcher = _agent(opportunities=(_opportunity(),), crisis_store=crisis_store)
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 0
    assert dispatcher.publishes == []


async def test_expired_safety_hold_allows_follow_up_after_case_closure() -> None:
    crisis_store = FakeCrisisCaseStore()
    crisis_store.seed_safety_hold(
        user_id=STUDENT,
        subject_id=SUBJECT,
        safety_hold_until=NOW - timedelta(minutes=1),
    )
    agent, store, dispatcher = _agent(opportunities=(_opportunity(),), crisis_store=crisis_store)
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 1
    assert len(dispatcher.publishes) == 1


async def test_recent_contact_respects_frequency_limit() -> None:
    agent, store, dispatcher = _agent(opportunities=(_opportunity(),))
    await _opt_in(store)
    await store.record_contact(user_id=STUDENT, subject_id=SUBJECT, at=NOW - timedelta(days=2))

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 0
    assert dispatcher.publishes == []


async def test_quiet_hours_suppress_follow_up() -> None:
    agent, store, dispatcher = _agent(
        opportunities=(_opportunity(),),
        now=NOW.replace(hour=3),
    )
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 0
    assert dispatcher.publishes == []


async def test_sessions_outside_two_to_five_day_window_are_skipped() -> None:
    agent, store, dispatcher = _agent(
        opportunities=(_opportunity(days_ago=1), _opportunity(days_ago=6)),
    )
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 0
    assert dispatcher.publishes == []


async def test_store_search_is_partitioned_by_scheduler_subject() -> None:
    agent, store, dispatcher = _agent(
        opportunities=(_opportunity(subject_id=SubjectId("geometry"), topic="triángulos"),),
    )
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 0
    assert dispatcher.publishes == []


async def test_at_most_one_dm_per_student_per_cycle() -> None:
    agent, store, dispatcher = _agent(
        opportunities=(_opportunity(topic="límites"), _opportunity(topic="series")),
    )
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 1
    assert len(dispatcher.publishes) == 1


async def test_most_recent_topic_bearing_opportunity_is_selected() -> None:
    agent, store, dispatcher = _agent(
        opportunities=(
            _opportunity(days_ago=4, topic="límites"),
            _opportunity(days_ago=2, topic=None),
            _opportunity(days_ago=3, topic="series"),
        ),
    )
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 1
    assert "series" in dispatcher.publishes[0].body


async def test_chat_model_draft_is_used_with_opt_out_note_appended() -> None:
    chat_model = FakeChatModel(
        [AIMessage(content="¿Cómo venís con límites? Si querés repasamos algo puntual.")]
    )
    agent, store, dispatcher = _agent(
        opportunities=(_opportunity(),),
        chat_model=chat_model,
    )
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 1
    body = dispatcher.publishes[0].body
    assert body.startswith("¿Cómo venís con límites?")
    assert "/seguimiento-desactivar" in body
    assert len(chat_model.invocations) == 1


async def test_chat_model_outage_falls_back_to_template() -> None:
    agent, store, dispatcher = _agent(
        opportunities=(_opportunity(),),
        chat_model=FakeChatModel([RuntimeError("model unavailable")]),
    )
    await _opt_in(store)

    sent = await agent.run_cycle(registration=_registration())

    assert sent == 1
    body = dispatcher.publishes[0].body
    assert "límites" in body
    assert "/seguimiento-desactivar" in body


async def test_overlong_chat_model_draft_falls_back_to_template() -> None:
    agent, store, dispatcher = _agent(
        opportunities=(_opportunity(),),
        chat_model=FakeChatModel([AIMessage(content="x" * 1000)]),
    )
    await _opt_in(store)

    await agent.run_cycle(registration=_registration())

    body = dispatcher.publishes[0].body
    assert "Hace unos días estuviste consultando" in body
    assert "/seguimiento-desactivar" in body


async def test_delivered_follow_up_is_not_resent_on_a_later_cycle() -> None:
    # In-window under both the clean (2-5 day) and temp (minute) window regimes,
    # and past the explicit 1-min cooldown by the second cycle — so only the
    # followed-up marker can explain the second cycle sending nothing.
    clock = _Clock(NOW)
    agent, store, dispatcher, _ = _agent_with_store(
        opportunities=(_opportunity(days_ago=3),),
        clock=clock,
        contact_interval=timedelta(minutes=1),
    )
    await _opt_in(store)

    first = await agent.run_cycle(registration=_registration())
    clock.now = NOW + timedelta(minutes=5)
    second = await agent.run_cycle(registration=_registration())

    assert first == 1
    assert second == 0
    assert len(dispatcher.publishes) == 1


async def test_completion_preserves_continuity_close_fact() -> None:
    clock = _Clock(NOW)
    agent, store, dispatcher, memory_store = _agent_with_store(
        opportunities=(_opportunity(days_ago=3, topic="límites"),),
        clock=clock,
        contact_interval=timedelta(minutes=1),
    )
    await _opt_in(store)

    await agent.run_cycle(registration=_registration())

    items = memory_store.search(("ltm", str(SUBJECT), str(STUDENT)))
    assert len(items) == 1
    value = items[0].value
    assert value["topic"] == "límites"
    assert value["origin_visibility"] == "public"
    assert value["followed_up_at"] is not None


async def test_new_doubt_still_followed_up_after_prior_is_completed() -> None:
    # Two distinct doubts (different session_closed_at); A4 sends one per cycle.
    # After the first is retired, the second must still fire on the next cycle.
    clock = _Clock(NOW)
    agent, store, dispatcher, _ = _agent_with_store(
        opportunities=(
            _opportunity(days_ago=3, topic="series"),
            _opportunity(days_ago=4, topic="límites"),
        ),
        clock=clock,
        contact_interval=timedelta(minutes=1),
    )
    await _opt_in(store)

    first = await agent.run_cycle(registration=_registration())
    clock.now = NOW + timedelta(minutes=5)
    second = await agent.run_cycle(registration=_registration())

    assert first == 1
    assert second == 1
    topics_sent = {publish.body for publish in dispatcher.publishes}
    assert len(topics_sent) == 2
    assert any("series" in body for body in topics_sent)
    assert any("límites" in body for body in topics_sent)
