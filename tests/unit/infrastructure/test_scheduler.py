"""Unit tests for the periodic agent scheduler."""

from __future__ import annotations

from datetime import UTC, datetime, time

from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    DiscordSurface,
    GuildId,
    SubjectDisplayName,
    SubjectId,
    SubjectRegistration,
)
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry
from discord_bot.infrastructure.scheduler import PeriodicAgentScheduler
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher

SUBJECT = SubjectId("algebra")
# Monday 2026-07-06 at 14:00 UTC — matches digest_day=0, digest_hour=14.
DIGEST_TIME = datetime(2026, 7, 6, 14, 30, tzinfo=UTC)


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


class RecordingFollowUpRunner:
    def __init__(self) -> None:
        self.cycles: list[SubjectId] = []

    async def run_cycle(self, *, registration: SubjectRegistration) -> int:
        self.cycles.append(registration.subject_id)
        return 0


class FixedDigestBuilder:
    async def build(self, *, subject_id: SubjectId) -> str:
        return f"digest de {subject_id}"


def _scheduler(
    *, now: datetime
) -> tuple[PeriodicAgentScheduler, RecordingFollowUpRunner, FakeOutboundDispatcher]:
    runner = RecordingFollowUpRunner()
    dispatcher = FakeOutboundDispatcher()
    scheduler = PeriodicAgentScheduler(
        subject_registry=InMemorySubjectRegistry(registrations={SUBJECT: _registration()}),
        follow_up_runner=runner,
        digest_builder=FixedDigestBuilder(),
        outbound_dispatcher=dispatcher,
        now=lambda: now,
    )
    return scheduler, runner, dispatcher


async def test_tick_runs_follow_up_cycle_per_registered_subject() -> None:
    scheduler, runner, _ = _scheduler(now=DIGEST_TIME.replace(hour=9))

    await scheduler.tick()

    assert runner.cycles == [SUBJECT]


async def test_weekly_digest_publishes_once_at_configured_day_and_hour() -> None:
    scheduler, _, dispatcher = _scheduler(now=DIGEST_TIME)

    await scheduler.tick()
    await scheduler.tick()

    assert len(dispatcher.publishes) == 1
    publish = dispatcher.publishes[0]
    assert publish.body == f"digest de {SUBJECT}"
    assert publish.publish_target.discord_surface is DiscordSurface.TEACHER_DIGEST


async def test_digest_does_not_publish_outside_configured_slot() -> None:
    wrong_hour, _, dispatcher_hour = _scheduler(now=DIGEST_TIME.replace(hour=15))
    wrong_day, _, dispatcher_day = _scheduler(now=datetime(2026, 7, 7, 14, 0, tzinfo=UTC))

    await wrong_hour.tick()
    await wrong_day.tick()

    assert dispatcher_hour.publishes == []
    assert dispatcher_day.publishes == []
