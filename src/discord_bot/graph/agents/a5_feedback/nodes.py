"""Node callables for A5's linear feedback graph."""

from __future__ import annotations

import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.runtime import Runtime

from discord_bot.domain.feedback import FeedbackAxis
from discord_bot.domain.models import CrisisLevel
from discord_bot.domain.ports.feedback_store import FeedbackEntryStored
from discord_bot.domain.turn import SpecialistReply
from discord_bot.graph.agents.a5_feedback.prompts import (
    CLASSIFY_FEEDBACK_SYSTEM,
    EMPTY_FEEDBACK_BODY,
    FEEDBACK_STORED_BODY,
    FEEDBACK_UNAVAILABLE_BODY,
    HOSTILE_FEEDBACK_BODY,
)
from discord_bot.graph.agents.a5_feedback.state import A5Context, A5State, ClassifyFeedback
from discord_bot.graph.tool_calling import structured_tool_call

_FEEDBACK_PREFIX = re.compile(r"^/feedback\b\s*", re.IGNORECASE)


def normalize_node(state: A5State) -> dict[str, Any]:
    """Strip an explicit feedback prefix and reject an empty response."""
    message = state["message"]
    explicit = bool(_FEEDBACK_PREFIX.search(message))
    body = _FEEDBACK_PREFIX.sub("", message).strip()
    update: dict[str, Any] = {
        "explicit": explicit,
        "body": body,
        "classification": None,
        "reply": None,
    }
    if not body:
        update["reply"] = SpecialistReply(
            body=EMPTY_FEEDBACK_BODY,
            handoff_required=False,
        )
    return update


async def classify_node(
    state: A5State,
    runtime: Runtime[A5Context],
) -> dict[str, Any]:
    """Apply A5's safety barrier, then force one structured classification."""
    if state.get("reply") is not None:
        return {}

    body = state["body"]
    safety = await runtime.context.safety_classifier.classify(message=body)
    crisis_level = safety.assigned_crisis_level()
    if crisis_level is None or crisis_level is not CrisisLevel.NONE:
        return {
            "reply": SpecialistReply(
                body=FEEDBACK_UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }

    classification = await structured_tool_call(
        model=runtime.context.chat_model,
        schema=ClassifyFeedback,
        messages=(
            SystemMessage(content=CLASSIFY_FEEDBACK_SYSTEM),
            HumanMessage(content=body),
        ),
    )
    return {"classification": classification}


async def store_or_reject_node(
    state: A5State,
    runtime: Runtime[A5Context],
) -> dict[str, SpecialistReply]:
    """Apply abstention rules or store one anonymous feedback entry."""
    existing_reply = state.get("reply")
    if existing_reply is not None:
        return {"reply": existing_reply}

    explicit = state["explicit"]
    classification = state.get("classification")
    if classification is None:
        if not explicit:
            return {"reply": SpecialistReply(body="", handoff_required=True)}
        return {
            "reply": SpecialistReply(
                body=FEEDBACK_UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }

    if classification.axis is FeedbackAxis.NOT_FEEDBACK:
        if explicit:
            return {
                "reply": SpecialistReply(
                    body=EMPTY_FEEDBACK_BODY,
                    handoff_required=False,
                )
            }
        return {"reply": SpecialistReply(body="", handoff_required=True)}

    stored = await runtime.context.feedback_store.add_entry(
        subject_id=runtime.context.subject_id,
        axis=classification.axis,
        body=state["body"],
        hostile=classification.hostile,
    )
    if not isinstance(stored, FeedbackEntryStored):
        return {
            "reply": SpecialistReply(
                body=FEEDBACK_UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }
    if classification.hostile:
        return {
            "reply": SpecialistReply(
                body=HOSTILE_FEEDBACK_BODY,
                handoff_required=False,
            )
        }
    return {
        "reply": SpecialistReply(
            body=FEEDBACK_STORED_BODY,
            handoff_required=False,
        )
    }
