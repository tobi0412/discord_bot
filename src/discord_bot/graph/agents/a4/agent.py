"""A4 plain scheduled component — opt-in proactive continuity DMs."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.store.base import BaseStore

from discord_bot.domain.models import (
    AssistanceMode,
    FollowUpOpportunity,
    UserId,
)
from discord_bot.domain.ports.crisis_case_store import CrisisCaseStore
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.graph.agents.a4.opportunities import list_follow_up_opportunities
from discord_bot.graph.agents.a4.predicates import _in_quiet_hours, _select_relevant

DEFAULT_CONTACT_INTERVAL = timedelta(days=7)
MAX_DRAFT_CHARS = 600

_DRAFT_SYSTEM = (
    "Redactá un único mensaje directo corto y cálido (máximo 3 oraciones, en "
    "español rioplatense) para retomar con un estudiante el tema que consultó "
    "hace unos días. Tono de invitación sin presión; nada de vigilancia, "
    "calificaciones ni anuncios oficiales. Respondé solo con el texto del "
    "mensaje, sin saludos de cierre ni instrucciones de opt-out."
)

OPT_OUT_NOTE = (
    "Si preferís que no te escriba más, usá /seguimiento-desactivar en el servidor de la materia."
)


class A4FollowUpAgent:
    """Send at most one soft opt-in DM per student per cycle; never public."""

    def __init__(
        self,
        *,
        store: BaseStore,
        follow_up_store: FollowUpStore,
        crisis_case_store: CrisisCaseStore,
        outbound_dispatcher: OutboundDispatcher,
        chat_model: BaseChatModel | None = None,
        now: Callable[[], datetime] | None = None,
        contact_interval: timedelta = DEFAULT_CONTACT_INTERVAL,
    ) -> None:
        self._store = store
        self._follow_up_store = follow_up_store
        self._crisis_case_store = crisis_case_store
        self._outbound_dispatcher = outbound_dispatcher
        self._chat_model = chat_model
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

        opportunities = await list_follow_up_opportunities(
            self._store,
            subject_id=registration.subject_id,
            now=now,
        )
        sent = 0
        contacted: set[UserId] = set()
        for opportunity in _select_relevant(opportunities, now=now):
            if opportunity.user_id in contacted:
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
        if active_case is not None:
            return False
        safety_hold_until = await self._crisis_case_store.safety_hold_until(
            user_id=opportunity.user_id,
            subject_id=opportunity.subject_id,
        )
        return safety_hold_until is None or safety_hold_until <= now

    async def _send_follow_up(self, *, opportunity: FollowUpOpportunity) -> bool:
        result = await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=await self._draft_body(opportunity),
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.dm(),
                subject_id=opportunity.subject_id,
                user_id=opportunity.user_id,
            )
        )
        return isinstance(result, OutboundDispatchDelivered)

    async def _draft_body(self, opportunity: FollowUpOpportunity) -> str:
        if self._chat_model is None:
            return _follow_up_body(opportunity)
        topic = opportunity.topic or "lo que estuviste trabajando"
        try:
            response = await self._chat_model.ainvoke(
                [
                    SystemMessage(content=_DRAFT_SYSTEM),
                    HumanMessage(content=f"Tema consultado: {topic}"),
                ]
            )
        except Exception:
            return _follow_up_body(opportunity)
        draft = response.content.strip() if isinstance(response.content, str) else ""
        if not draft or len(draft) > MAX_DRAFT_CHARS:
            return _follow_up_body(opportunity)
        return f"{draft}\n{OPT_OUT_NOTE}"


def _follow_up_body(opportunity: FollowUpOpportunity) -> str:
    topic = opportunity.topic or "lo que estuviste trabajando"
    return (
        f"¡Hola! Hace unos días estuviste consultando sobre {topic}. "
        "Si querés, retomamos con un repaso corto o alguna duda que te haya "
        f"quedado. Sin apuro.\n{OPT_OUT_NOTE}"
    )
