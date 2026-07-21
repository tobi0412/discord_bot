"""Periodic scheduler — A4 follow-up cycles and weekly A5 digests."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime

from discord_bot.domain.models import (
    AssistanceMode,
    DiscordSurface,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.date_reminder_runner import DateReminderRunner
from discord_bot.domain.ports.digest_builder import DigestBuilder
from discord_bot.domain.ports.digest_delivery_log import DigestDeliveryLog
from discord_bot.domain.ports.follow_up_cycle_runner import FollowUpCycleRunner
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDeliveryOptions,
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.retention_sweep_runner import RetentionSweepRunner
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.subject import SubjectRegistration

logger = logging.getLogger(__name__)

DEFAULT_TICK_INTERVAL_SECONDS = 3600.0

SCHEDULER_USER = UserId("scheduler")


class PeriodicAgentScheduler:
    """One-pass tick: retention, date reminders, A4 follow-up, weekly digests.

    The Discord client owns the periodic loop (``discord.ext.tasks``); this
    adapter stays framework-free and only implements ``tick``.
    """

    def __init__(
        self,
        *,
        subject_registry: SubjectRegistry,
        retention_sweep_runner: RetentionSweepRunner | None = None,
        date_reminder_runner: DateReminderRunner | None = None,
        follow_up_runner: FollowUpCycleRunner | None = None,
        digest_builder: DigestBuilder | None = None,
        outbound_dispatcher: OutboundDispatcher,
        digest_delivery_log: DigestDeliveryLog | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._subject_registry = subject_registry
        self._retention_sweep_runner = retention_sweep_runner
        self._date_reminder_runner = date_reminder_runner
        self._follow_up_runner = follow_up_runner
        self._digest_builder = digest_builder
        self._outbound_dispatcher = outbound_dispatcher
        self._now = now or (lambda: datetime.now(UTC))
        self._digest_delivery_log = digest_delivery_log
        self._digest_sent_on: dict[SubjectId, date] = {}

    async def tick(self) -> None:
        """Run one scheduler pass over every registered subject."""
        await self._run_retention_sweep()
        registrations = await self._subject_registry.list_subject_registrations()
        for registration in registrations:
            await self._run_date_reminders(registration)
            await self._run_follow_up(registration)
            await self._maybe_publish_digest(registration)

    async def _run_retention_sweep(self) -> None:
        if self._retention_sweep_runner is None:
            return
        try:
            await self._retention_sweep_runner.run_sweep()
        except Exception:
            logger.exception("retention sweep failed")

    async def _run_date_reminders(self, registration: SubjectRegistration) -> None:
        if self._date_reminder_runner is None:
            return
        try:
            await self._date_reminder_runner.run_for_subject(registration=registration)
        except Exception:
            logger.exception("date reminder cycle failed for subject %s", registration.subject_id)

    async def _run_follow_up(self, registration: SubjectRegistration) -> None:
        if self._follow_up_runner is None:
            return
        try:
            await self._follow_up_runner.run_cycle(registration=registration)
        except Exception:
            logger.exception("follow-up cycle failed for subject %s", registration.subject_id)

    async def _maybe_publish_digest(self, registration: SubjectRegistration) -> None:
        if self._digest_builder is None:
            return
        now = self._now()
        if now.weekday() != registration.digest_day:
            return
        if now.hour != registration.digest_hour:
            return
        if await self._digest_already_sent(registration.subject_id, now.date()):
            return
        try:
            payload = await self._digest_builder.build(subject_id=registration.subject_id)
            await self._outbound_dispatcher.dispatch(
                OutboundDispatchRequest(
                    body=payload.body,
                    assistance_mode=AssistanceMode.NORMAL,
                    publish_target=PublishTarget.surface(DiscordSurface.TEACHER_DIGEST),
                    subject_id=registration.subject_id,
                    user_id=SCHEDULER_USER,
                    delivery_options=OutboundDeliveryOptions(embed=payload.embed),
                )
            )
            await self._record_digest_sent(registration.subject_id, now.date())
        except Exception:
            logger.exception("weekly digest failed for subject %s", registration.subject_id)

    async def _digest_already_sent(self, subject_id: SubjectId, on_date: date) -> bool:
        if self._digest_delivery_log is not None:
            return await self._digest_delivery_log.was_sent(subject_id=subject_id, on_date=on_date)
        return self._digest_sent_on.get(subject_id) == on_date

    async def _record_digest_sent(self, subject_id: SubjectId, on_date: date) -> None:
        if self._digest_delivery_log is not None:
            await self._digest_delivery_log.record_sent(subject_id=subject_id, on_date=on_date)
            return
        self._digest_sent_on[subject_id] = on_date
