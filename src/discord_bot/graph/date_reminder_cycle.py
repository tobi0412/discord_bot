"""Sibling scheduler cycle: soft DMs for approaching Config Store date milestones."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime

from langgraph.store.base import BaseStore

from discord_bot.domain.config_date_milestones import (
    ConfigDateMilestone,
    local_today,
    matching_reminder_horizons,
    parse_config_date_milestones,
    reminder_dedup_key,
)
from discord_bot.domain.config_update import ConfigStoreField
from discord_bot.domain.models import AssistanceMode, SubjectId, UserId
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.crisis_case_store import CrisisCaseStore
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.quiet_hours import in_quiet_hours
from discord_bot.domain.subject import SubjectRegistration

OPT_OUT_NOTE = "Si no querés más mensajes de seguimiento: /seguimiento-desactivar"


def _reminder_body(*, label: str, event_date_iso: str, horizon_days: int) -> str:
    when = {
        30: "en aproximadamente un mes",
        7: "en aproximadamente una semana",
        1: "mañana",
    }.get(horizon_days, f"en {horizon_days} días")
    return (
        f"Recordatorio personal de seguimiento (no es un anuncio oficial): "
        f"según las fechas publicadas de la cursada, «{label}» es {when} "
        f"({event_date_iso}).\n"
        f"Fuente: Config Store / dates\n"
        f"{OPT_OUT_NOTE}"
    )


class DateReminderCycle:
    """Framework-free date-reminder pass; isolated from A4 LTM follow-up."""

    def __init__(
        self,
        *,
        store: BaseStore,
        config_store: ConfigStore,
        follow_up_store: FollowUpStore,
        crisis_case_store: CrisisCaseStore,
        outbound_dispatcher: OutboundDispatcher,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._config_store = config_store
        self._follow_up_store = follow_up_store
        self._crisis_case_store = crisis_case_store
        self._outbound_dispatcher = outbound_dispatcher
        self._now = now or (lambda: datetime.now(UTC))

    async def run_for_subject(self, *, registration: SubjectRegistration) -> int:
        now = self._now()
        if in_quiet_hours(
            now=now,
            start=registration.quiet_hours_start,
            end=registration.quiet_hours_end,
        ):
            return 0

        dates_result = await self._config_store.get_field(
            subject_id=registration.subject_id,
            field=ConfigStoreField.DATES,
        )
        published = dates_result.published()
        if published is None:
            return 0
        dates_text, _source_version = published
        if not isinstance(dates_text, str) or not dates_text.strip():
            return 0

        today = local_today(now, timezone_name=registration.course_timezone)
        milestones = parse_config_date_milestones(dates_text, today=today)
        due = _due_reminders(milestones, today=today)
        if not due:
            return 0

        recipients = await self._follow_up_store.list_contactable(
            subject_id=registration.subject_id
        )
        if not recipients:
            return 0

        sent = 0
        for user_id in recipients:
            if not await self._recipient_allowed(
                user_id=user_id,
                subject_id=registration.subject_id,
                now=now,
            ):
                continue
            for milestone, horizon_days in due:
                if await self._already_sent(
                    subject_id=registration.subject_id,
                    user_id=user_id,
                    milestone=milestone,
                    horizon_days=horizon_days,
                ):
                    continue
                body = _reminder_body(
                    label=milestone.label,
                    event_date_iso=milestone.event_date.isoformat(),
                    horizon_days=horizon_days,
                )
                result = await self._outbound_dispatcher.dispatch(
                    OutboundDispatchRequest(
                        body=body,
                        assistance_mode=AssistanceMode.NORMAL,
                        publish_target=PublishTarget.dm(),
                        subject_id=registration.subject_id,
                        user_id=user_id,
                    )
                )
                if not isinstance(result, OutboundDispatchDelivered):
                    continue
                await self._mark_sent(
                    subject_id=registration.subject_id,
                    user_id=user_id,
                    milestone=milestone,
                    horizon_days=horizon_days,
                    at=now,
                )
                sent += 1
        return sent

    async def _recipient_allowed(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        now: datetime,
    ) -> bool:
        prefs = await self._follow_up_store.get_preferences(
            user_id=user_id,
            subject_id=subject_id,
        )
        if not prefs.follow_up_enabled or not prefs.dm_contactable:
            return False
        active = await self._crisis_case_store.find_active_case(
            user_id=user_id,
            subject_id=subject_id,
        )
        if active is not None:
            return False
        hold = await self._crisis_case_store.safety_hold_until(
            user_id=user_id,
            subject_id=subject_id,
        )
        return hold is None or hold <= now

    async def _already_sent(
        self,
        *,
        subject_id: SubjectId,
        user_id: UserId,
        milestone: ConfigDateMilestone,
        horizon_days: int,
    ) -> bool:
        key = reminder_dedup_key(
            user_id=str(user_id),
            label=milestone.label,
            horizon_days=horizon_days,
            event_date=milestone.event_date,
        )
        item = await self._store.aget(("date_reminders", str(subject_id)), key)
        return item is not None

    async def _mark_sent(
        self,
        *,
        subject_id: SubjectId,
        user_id: UserId,
        milestone: ConfigDateMilestone,
        horizon_days: int,
        at: datetime,
    ) -> None:
        key = reminder_dedup_key(
            user_id=str(user_id),
            label=milestone.label,
            horizon_days=horizon_days,
            event_date=milestone.event_date,
        )
        await self._store.aput(
            ("date_reminders", str(subject_id)),
            key,
            {
                "user_id": str(user_id),
                "label": milestone.label,
                "horizon_days": horizon_days,
                "event_date": milestone.event_date.isoformat(),
                "sent_at": at.isoformat(),
            },
        )


def _due_reminders(
    milestones: tuple[ConfigDateMilestone, ...],
    *,
    today: date,
) -> tuple[tuple[ConfigDateMilestone, int], ...]:
    due: list[tuple[ConfigDateMilestone, int]] = []
    for milestone in milestones:
        for horizon in matching_reminder_horizons(
            event_date=milestone.event_date,
            today=today,
        ):
            due.append((milestone, horizon))
    return tuple(due)
