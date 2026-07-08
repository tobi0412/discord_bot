"""A4 follow-up agent — opt-in proactive continuity DMs."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta

from discord_bot.domain.models import (
    AssistanceMode,
    FollowUpOpportunity,
    SubjectRegistration,
    UserId,
)
from discord_bot.domain.ports.crisis_case_store import CrisisCaseStore
from discord_bot.domain.ports.follow_up_opportunity_source import (
    FollowUpOpportunitySource,
)
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)

MIN_DAYS_AFTER_SESSION = 2
MAX_DAYS_AFTER_SESSION = 5
DEFAULT_CONTACT_INTERVAL = timedelta(days=7)

OPT_OUT_NOTE = (
    "Si preferís que no te escriba más, usá /seguimiento-desactivar en el servidor de la materia."
)


class A4FollowUpAgent:
    """Send at most one soft opt-in DM per student per cycle; never public."""

    def __init__(
        self,
        *,
        opportunity_source: FollowUpOpportunitySource,
        follow_up_store: FollowUpStore,
        crisis_case_store: CrisisCaseStore,
        outbound_dispatcher: OutboundDispatcher,
        now: Callable[[], datetime] | None = None,
        contact_interval: timedelta = DEFAULT_CONTACT_INTERVAL,
    ) -> None:
        self._opportunity_source = opportunity_source
        self._follow_up_store = follow_up_store
        self._crisis_case_store = crisis_case_store
        self._outbound_dispatcher = outbound_dispatcher
        self._now = now or (lambda: datetime.now(UTC))
        self._contact_interval = contact_interval

    async def run_cycle(self, *, registration: SubjectRegistration) -> int:
        """Evaluate one subject's opportunities; return how many DMs were sent."""
        now = self._now()
        if _in_quiet_hours(
            now=now,
            start=registration.quiet_hours_start,
            end=registration.quiet_hours_end,
        ):
            return 0

        opportunities = await self._opportunity_source.list_follow_up_opportunities(
            subject_id=registration.subject_id,
            now=now,
        )
        sent = 0
        contacted: set[UserId] = set()
        for opportunity in opportunities:
            if opportunity.user_id in contacted:
                continue
            if not _in_window(opportunity=opportunity, now=now):
                continue
            if not await self._eligible(opportunity=opportunity, now=now):
                continue

            delivered = await self._send_follow_up(opportunity=opportunity)
            if delivered:
                await self._follow_up_store.record_contact(
                    user_id=opportunity.user_id,
                    subject_id=opportunity.subject_id,
                    at=now,
                )
                contacted.add(opportunity.user_id)
                sent += 1
        return sent

    async def _eligible(
        self,
        *,
        opportunity: FollowUpOpportunity,
        now: datetime,
    ) -> bool:
        preferences = await self._follow_up_store.get_preferences(
            user_id=opportunity.user_id,
            subject_id=opportunity.subject_id,
        )
        if not preferences.follow_up_enabled or not preferences.dm_contactable:
            return False
        if (
            preferences.last_contact_at is not None
            and now - preferences.last_contact_at < self._contact_interval
        ):
            return False
        active_case = await self._crisis_case_store.find_active_case(
            user_id=opportunity.user_id,
            subject_id=opportunity.subject_id,
        )
        return active_case is None

    async def _send_follow_up(self, *, opportunity: FollowUpOpportunity) -> bool:
        result = await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=_follow_up_body(opportunity),
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.dm(),
                subject_id=opportunity.subject_id,
                user_id=opportunity.user_id,
            )
        )
        return isinstance(result, OutboundDispatchDelivered)


def _in_window(*, opportunity: FollowUpOpportunity, now: datetime) -> bool:
    elapsed = now - opportunity.session_closed_at
    return (
        timedelta(days=MIN_DAYS_AFTER_SESSION) <= elapsed <= timedelta(days=MAX_DAYS_AFTER_SESSION)
    )


def _in_quiet_hours(*, now: datetime, start: time, end: time) -> bool:
    current = now.timetz().replace(tzinfo=None)
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def _follow_up_body(opportunity: FollowUpOpportunity) -> str:
    topic = opportunity.topic or "lo que estuviste trabajando"
    return (
        f"¡Hola! Hace unos días estuviste consultando sobre {topic}. "
        "Si querés, retomamos con un repaso corto o alguna duda que te haya "
        f"quedado. Sin apuro.\n{OPT_OUT_NOTE}"
    )
