"""Compiled A4 scheduled follow-up graph and agent facade."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import cast

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.base import BaseStore

from discord_bot.domain.ports.crisis_case_store import CrisisCaseStore
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.outbound_dispatcher import OutboundDispatcher
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.graph.agents.a4_follow_up.nodes import (
    attach_opt_out_node,
    dispatch_node,
    draft_node,
    eligibility_node,
)
from discord_bot.graph.agents.a4_follow_up.state import A4Context, A4State

DEFAULT_CONTACT_INTERVAL = timedelta(days=7)
DEFAULT_MIN_AFTER_SESSION = timedelta(days=2)
DEFAULT_MAX_AFTER_SESSION = timedelta(days=5)
DEFAULT_OPPORTUNITY_LOOKBACK = timedelta(days=6)


def build_a4_graph() -> CompiledStateGraph[A4State, A4Context, A4State, A4State]:
    """Compile the stateless linear scheduled follow-up graph."""
    graph: StateGraph[A4State, A4Context, A4State, A4State] = StateGraph(
        A4State,
        context_schema=A4Context,
    )
    graph.add_node("a4_eligibility", eligibility_node)
    graph.add_node("a4_draft", draft_node)
    graph.add_node("a4_attach_opt_out", attach_opt_out_node)
    graph.add_node("a4_dispatch", dispatch_node)
    graph.add_edge(START, "a4_eligibility")
    graph.add_edge("a4_eligibility", "a4_draft")
    graph.add_edge("a4_draft", "a4_attach_opt_out")
    graph.add_edge("a4_attach_opt_out", "a4_dispatch")
    graph.add_edge("a4_dispatch", END)
    return graph.compile()


class A4FollowUpAgent:
    """Send at most one soft opt-in DM per student per scheduled subject cycle."""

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
        min_after_session: timedelta = DEFAULT_MIN_AFTER_SESSION,
        max_after_session: timedelta = DEFAULT_MAX_AFTER_SESSION,
        opportunity_lookback: timedelta = DEFAULT_OPPORTUNITY_LOOKBACK,
    ) -> None:
        if min_after_session < timedelta(0) or max_after_session < timedelta(0):
            raise ValueError("A4 follow-up window must be non-negative")
        if min_after_session > max_after_session:
            raise ValueError("A4 min_after_session must be <= max_after_session")
        self._store = store
        self._follow_up_store = follow_up_store
        self._crisis_case_store = crisis_case_store
        self._outbound_dispatcher = outbound_dispatcher
        self._chat_model = chat_model
        self._now = now or (lambda: datetime.now(UTC))
        self._contact_interval = contact_interval
        self._min_after_session = min_after_session
        self._max_after_session = max_after_session
        self._opportunity_lookback = opportunity_lookback
        self._graph = build_a4_graph()

    async def run_cycle(self, *, registration: SubjectRegistration) -> int:
        """Run A4 outside turn_graph and return the number of delivered DMs."""
        result = cast(
            A4State,
            await self._graph.ainvoke(
                {},
                context=A4Context(
                    registration=registration,
                    store=self._store,
                    follow_up_store=self._follow_up_store,
                    crisis_case_store=self._crisis_case_store,
                    outbound_dispatcher=self._outbound_dispatcher,
                    chat_model=self._chat_model,
                    now=self._now(),
                    contact_interval=self._contact_interval,
                    min_after_session=self._min_after_session,
                    max_after_session=self._max_after_session,
                    opportunity_lookback=self._opportunity_lookback,
                ),
            ),
        )
        return result.get("sent_count", 0)
