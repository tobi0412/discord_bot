"""Unit tests for soft Config date reminder cycle."""

from __future__ import annotations

from datetime import UTC, datetime, time

from langgraph.store.memory import InMemoryStore

from discord_bot.domain.config_update import ConfigStoreField
from discord_bot.domain.crisis import CrisisCase
from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisLevel,
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SourceVersion,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.graph.date_reminder_cycle import DateReminderCycle
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.crisis_case_store import FakeCrisisCaseStore
from tests.fakes.follow_up import FakeFollowUpStore
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher

SUBJECT = SubjectId("algebra")
STUDENT_A = UserId("student-a")
STUDENT_B = UserId("student-b")
# 2026-07-21 — Parcial 1 on 2026-08-20 is exactly 30 days away.
NOW = datetime(2026, 7, 21, 15, 0, tzinfo=UTC)
VERSION = SourceVersion("v1")


def _registration() -> SubjectRegistration:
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
        quiet_hours_start=time(2, 0),
        quiet_hours_end=time(10, 0),
        digest_day=0,
        digest_hour=14,
    )


def _cycle(
    *,
    now: datetime = NOW,
    config: FakeConfigStore | None = None,
    follow_up: FakeFollowUpStore | None = None,
    crisis: FakeCrisisCaseStore | None = None,
    dispatcher: FakeOutboundDispatcher | None = None,
    store: InMemoryStore | None = None,
) -> tuple[
    DateReminderCycle,
    FakeConfigStore,
    FakeFollowUpStore,
    FakeOutboundDispatcher,
    InMemoryStore,
]:
    config_store = config or FakeConfigStore()
    follow_up_store = follow_up or FakeFollowUpStore()
    crisis_store = crisis or FakeCrisisCaseStore()
    outbound = dispatcher or FakeOutboundDispatcher()
    memory = store or InMemoryStore()
    cycle = DateReminderCycle(
        store=memory,
        config_store=config_store,
        follow_up_store=follow_up_store,
        crisis_case_store=crisis_store,
        outbound_dispatcher=outbound,
        now=lambda: now,
    )
    return cycle, config_store, follow_up_store, outbound, memory


async def test_sends_soft_dm_to_all_contactable_on_horizon_day() -> None:
    cycle, config, follow_up, dispatcher, _ = _cycle()
    config.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Parcial 1: 20-ago-2026\n",
        source_version=VERSION,
    )
    await follow_up.set_follow_up(
        user_id=STUDENT_A, subject_id=SUBJECT, enabled=True, dm_contactable=True
    )
    await follow_up.set_follow_up(
        user_id=STUDENT_B, subject_id=SUBJECT, enabled=True, dm_contactable=True
    )
    await follow_up.set_follow_up(
        user_id=UserId("opted-out"),
        subject_id=SUBJECT,
        enabled=False,
        dm_contactable=True,
    )

    sent = await cycle.run_for_subject(registration=_registration())

    assert sent == 2
    assert len(dispatcher.publishes) == 2
    recipients = {request.user_id for request in dispatcher.publishes}
    assert recipients == {STUDENT_A, STUDENT_B}
    body = dispatcher.publishes[0].body
    assert "no es un anuncio oficial" in body
    assert "Parcial 1" in body
    assert "/seguimiento-desactivar" in body
    # Must not burn A4's contact cooldown.
    prefs = await follow_up.get_preferences(user_id=STUDENT_A, subject_id=SUBJECT)
    assert prefs.last_contact_at is None


async def test_dedup_prevents_second_send_same_horizon() -> None:
    store = InMemoryStore()
    cycle, config, follow_up, dispatcher, _ = _cycle(store=store)
    config.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Parcial 1: 20-ago-2026\n",
        source_version=VERSION,
    )
    await follow_up.set_follow_up(
        user_id=STUDENT_A, subject_id=SUBJECT, enabled=True, dm_contactable=True
    )

    first = await cycle.run_for_subject(registration=_registration())
    second = await cycle.run_for_subject(registration=_registration())

    assert first == 1
    assert second == 0
    assert len(dispatcher.publishes) == 1


async def test_skips_during_quiet_hours_and_active_crisis() -> None:
    quiet_now = datetime(2026, 7, 21, 5, 0, tzinfo=UTC)
    cycle_quiet, config, follow_up, dispatcher, _ = _cycle(now=quiet_now)
    config.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Parcial 1: 20-ago-2026\n",
        source_version=VERSION,
    )
    await follow_up.set_follow_up(
        user_id=STUDENT_A, subject_id=SUBJECT, enabled=True, dm_contactable=True
    )

    assert await cycle_quiet.run_for_subject(registration=_registration()) == 0
    assert dispatcher.publishes == []

    crisis = FakeCrisisCaseStore()
    crisis.seed_active_case(
        CrisisCase(
            case_id=CrisisCaseId("case-1"),
            user_id=STUDENT_A,
            subject_id=SUBJECT,
            crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
            opened_at=NOW,
        )
    )
    cycle_crisis, _, _, dispatcher_crisis, _ = _cycle(
        config=config, follow_up=follow_up, crisis=crisis
    )
    assert await cycle_crisis.run_for_subject(registration=_registration()) == 0
    assert dispatcher_crisis.publishes == []
