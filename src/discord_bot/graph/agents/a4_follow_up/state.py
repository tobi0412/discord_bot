"""A4 run context, graph state, and follow-up draft artifacts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.store.base import BaseStore

from discord_bot.domain.models import FollowUpOpportunity
from discord_bot.domain.ports.crisis_case_store import CrisisCaseStore
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.outbound_dispatcher import OutboundDispatcher
from discord_bot.domain.subject import SubjectRegistration


@dataclass(frozen=True, slots=True)
class A4Context:
    """Run-scoped schedule, dependencies, and immutable cycle time."""

    registration: SubjectRegistration
    store: BaseStore
    follow_up_store: FollowUpStore
    crisis_case_store: CrisisCaseStore
    outbound_dispatcher: OutboundDispatcher
    chat_model: BaseChatModel | None
    now: datetime
    contact_interval: timedelta
    min_after_session: timedelta
    max_after_session: timedelta
    opportunity_lookback: timedelta


@dataclass(frozen=True, slots=True)
class A4Draft:
    """One eligible opportunity paired with its current draft body."""

    opportunity: FollowUpOpportunity
    body: str


class A4State(TypedDict, total=False):
    """Stateless-per-cycle A4 artifacts passed through the linear graph."""

    eligible_opportunities: tuple[FollowUpOpportunity, ...]
    drafts: tuple[A4Draft, ...]
    prepared_drafts: tuple[A4Draft, ...]
    sent_count: int
