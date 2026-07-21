"""Unit tests for the periodic agent scheduler."""

from __future__ import annotations

from datetime import UTC, datetime, time

from discord_bot.adapters.scheduler import PeriodicAgentScheduler
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    DiscordSurface,
    GuildId,
    SubjectDisplayName,
    SubjectId,
)
from discord_bot.domain.ports.digest_builder import DigestPayload
from discord_bot.domain.ports.outbound_dispatcher import OutboundEmbed
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry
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
    async def build(self, *, subject_id: SubjectId) -> DigestPayload:
        return DigestPayload(
            body=f"digest de {subject_id}",
            embed=OutboundEmbed(title=f"Digest {subject_id}"),
        )


class RecordingSweepRunner:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    async def run_sweep(self) -> int:
        self._events.append("sweep")
        return 0


class FailingSweepRunner:
    async def run_sweep(self) -> int:
        raise RuntimeError("store unavailable")


class OrderedFollowUpRunner:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    async def run_cycle(self, *, registration: SubjectRegistration) -> int:
        self._events.append(f"follow-up:{registration.subject_id}")
        return 0


class OrderedDigestBuilder:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    async def build(self, *, subject_id: SubjectId) -> DigestPayload:
        self._events.append(f"digest:{subject_id}")
        return DigestPayload(body="digest", embed=OutboundEmbed(title="Digest"))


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


class OrderedDateReminderRunner:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    async def run_for_subject(self, *, registration: SubjectRegistration) -> int:
        self._events.append(f"date-reminders:{registration.subject_id}")
        return 0


class FailingDateReminderRunner:
    async def run_for_subject(self, *, registration: SubjectRegistration) -> int:
        raise RuntimeError("date reminders unavailable")


async def test_tick_runs_global_sweep_before_follow_up_and_digest() -> None:
    events: list[str] = []
    scheduler = PeriodicAgentScheduler(
        subject_registry=InMemorySubjectRegistry(registrations={SUBJECT: _registration()}),
        retention_sweep_runner=RecordingSweepRunner(events),
        date_reminder_runner=OrderedDateReminderRunner(events),
        follow_up_runner=OrderedFollowUpRunner(events),
        digest_builder=OrderedDigestBuilder(events),
        outbound_dispatcher=FakeOutboundDispatcher(),
        now=lambda: DIGEST_TIME,
    )

    await scheduler.tick()

    assert events == [
        "sweep",
        "date-reminders:algebra",
        "follow-up:algebra",
        "digest:algebra",
    ]


async def test_date_reminder_failure_does_not_stop_follow_up() -> None:
    runner = RecordingFollowUpRunner()
    scheduler = PeriodicAgentScheduler(
        subject_registry=InMemorySubjectRegistry(registrations={SUBJECT: _registration()}),
        date_reminder_runner=FailingDateReminderRunner(),
        follow_up_runner=runner,
        outbound_dispatcher=FakeOutboundDispatcher(),
        now=lambda: DIGEST_TIME,
    )

    await scheduler.tick()

    assert runner.cycles == [SUBJECT]


async def test_sweep_failure_does_not_stop_follow_up() -> None:
    runner = RecordingFollowUpRunner()
    scheduler = PeriodicAgentScheduler(
        subject_registry=InMemorySubjectRegistry(registrations={SUBJECT: _registration()}),
        retention_sweep_runner=FailingSweepRunner(),
        follow_up_runner=runner,
        outbound_dispatcher=FakeOutboundDispatcher(),
        now=lambda: DIGEST_TIME,
    )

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
    assert publish.delivery_options is not None
    assert publish.delivery_options.embed is not None
    assert publish.delivery_options.embed.title == f"Digest {SUBJECT}"


async def test_digest_does_not_publish_outside_configured_slot() -> None:
    wrong_hour, _, dispatcher_hour = _scheduler(now=DIGEST_TIME.replace(hour=15))
    wrong_day, _, dispatcher_day = _scheduler(now=datetime(2026, 7, 7, 14, 0, tzinfo=UTC))

    await wrong_hour.tick()
    await wrong_day.tick()

    assert dispatcher_hour.publishes == []
    assert dispatcher_day.publishes == []
