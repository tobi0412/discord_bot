"""Node callables and deterministic helpers for the A4 follow-up graph."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.runtime import Runtime

from discord_bot.domain.models import AssistanceMode, FollowUpOpportunity, UserId
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.quiet_hours import in_quiet_hours
from discord_bot.graph.agents.a4_follow_up.opportunities import (
    list_follow_up_opportunities,
    mark_followed_up,
)
from discord_bot.graph.agents.a4_follow_up.predicates import _select_relevant
from discord_bot.graph.agents.a4_follow_up.prompts import (
    DRAFT_SYSTEM,
    DRAFT_USER_TEMPLATE,
    FALLBACK_BODY_TEMPLATE,
    FALLBACK_TOPIC,
    MAX_DRAFT_CHARS,
    OPT_OUT_NOTE,
)
from discord_bot.graph.agents.a4_follow_up.state import A4Context, A4Draft, A4State
from discord_bot.graph.langsmith_observability import (
    ObservabilityOutcome,
    attach_run_metadata,
)


async def eligibility_node(
    state: A4State,
    runtime: Runtime[A4Context],
) -> dict[str, Any]:
    """Select opportunities that pass every deterministic A4 contact gate."""
    del state
    context = runtime.context
    registration = context.registration
    if in_quiet_hours(
        now=context.now,
        start=registration.quiet_hours_start,
        end=registration.quiet_hours_end,
    ):
        return {"eligible_opportunities": ()}

    opportunities = await list_follow_up_opportunities(
        context.store,
        subject_id=registration.subject_id,
        now=context.now,
        lookback=context.opportunity_lookback,
    )
    eligible: list[FollowUpOpportunity] = []
    for opportunity in _select_relevant(
        opportunities,
        now=context.now,
        min_after_session=context.min_after_session,
        max_after_session=context.max_after_session,
    ):
        if await _is_eligible(opportunity=opportunity, context=context):
            eligible.append(opportunity)
    attach_run_metadata(
        agent_id="a4",
        eligible_count=len(eligible),
        outcome=(ObservabilityOutcome.OK if eligible else ObservabilityOutcome.SKIPPED),
    )
    return {"eligible_opportunities": tuple(eligible)}


async def draft_node(
    state: A4State,
    runtime: Runtime[A4Context],
) -> dict[str, Any]:
    """Draft one soft message per eligible student, falling back to the template."""
    drafts = [
        A4Draft(
            opportunity=opportunity,
            body=await _draft_body(opportunity=opportunity, context=runtime.context),
        )
        for opportunity in state.get("eligible_opportunities", ())
    ]
    return {"drafts": tuple(drafts)}


def attach_opt_out_node(state: A4State) -> dict[str, Any]:
    """Append the preserved opt-out instruction to every draft."""
    prepared = tuple(
        A4Draft(
            opportunity=draft.opportunity,
            body=f"{draft.body}\n{OPT_OUT_NOTE}",
        )
        for draft in state.get("drafts", ())
    )
    return {"prepared_drafts": prepared}


async def dispatch_node(
    state: A4State,
    runtime: Runtime[A4Context],
) -> dict[str, Any]:
    """Dispatch DMs through the sole writer and record only delivered contacts."""
    context = runtime.context
    sent = 0
    contacted: set[UserId] = set()
    for draft in state.get("prepared_drafts", ()):
        opportunity = draft.opportunity
        if opportunity.user_id in contacted:
            continue
        if not await _is_eligible(opportunity=opportunity, context=context):
            continue
        result = await context.outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=draft.body,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.dm(),
                subject_id=opportunity.subject_id,
                user_id=opportunity.user_id,
            )
        )
        if not isinstance(result, OutboundDispatchDelivered):
            continue
        await context.follow_up_store.record_contact(
            user_id=opportunity.user_id,
            subject_id=opportunity.subject_id,
            at=context.now,
        )
        # Consume the doubt so it is never re-selected on a later tick (the
        # cooldown only spaces out *distinct* doubts; this retires this one).
        await mark_followed_up(
            context.store,
            subject_id=opportunity.subject_id,
            user_id=opportunity.user_id,
            session_closed_at=opportunity.session_closed_at,
            at=context.now,
        )
        contacted.add(opportunity.user_id)
        sent += 1
    return {"sent_count": sent}


async def _is_eligible(*, opportunity: FollowUpOpportunity, context: A4Context) -> bool:
    preferences = await context.follow_up_store.get_preferences(
        user_id=opportunity.user_id,
        subject_id=opportunity.subject_id,
    )
    if not preferences.follow_up_enabled or not preferences.dm_contactable:
        return False
    if (
        preferences.last_contact_at is not None
        and context.now - preferences.last_contact_at < context.contact_interval
    ):
        return False

    active_case = await context.crisis_case_store.find_active_case(
        user_id=opportunity.user_id,
        subject_id=opportunity.subject_id,
    )
    if active_case is not None:
        return False
    safety_hold_until = await context.crisis_case_store.safety_hold_until(
        user_id=opportunity.user_id,
        subject_id=opportunity.subject_id,
    )
    return safety_hold_until is None or safety_hold_until <= context.now


async def _draft_body(*, opportunity: FollowUpOpportunity, context: A4Context) -> str:
    topic = opportunity.topic or FALLBACK_TOPIC
    if context.chat_model is None:
        return _fallback_body(topic)
    try:
        response = await context.chat_model.ainvoke(
            [
                SystemMessage(content=DRAFT_SYSTEM),
                HumanMessage(content=DRAFT_USER_TEMPLATE.format(topic=topic)),
            ]
        )
        draft = response.content.strip() if isinstance(response.content, str) else ""
    except Exception:
        return _fallback_body(topic)
    if not draft or len(draft) > MAX_DRAFT_CHARS:
        return _fallback_body(topic)
    return draft


def _fallback_body(topic: str) -> str:
    return FALLBACK_BODY_TEMPLATE.format(topic=topic)
