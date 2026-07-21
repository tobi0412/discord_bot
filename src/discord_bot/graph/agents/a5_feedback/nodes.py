"""Node callables for A5's linear feedback graph."""

from __future__ import annotations

import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.runtime import Runtime

from discord_bot.domain.crisis import CRISIS_ESCALATION_LEVELS
from discord_bot.domain.feedback import (
    FEEDBACK_STORAGE_AXES,
    FeedbackAxis,
    HostileFeedbackNotice,
    feedback_excerpt,
)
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
from discord_bot.graph.langsmith_observability import (
    ObservabilityOutcome,
    attach_run_metadata,
)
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
    """Apply A5's safety barrier, then force one segmented classification."""
    if state.get("reply") is not None:
        return {}

    body = state["body"]
    safety = await runtime.context.safety_classifier.classify(message=body)
    crisis_level = safety.assigned_crisis_level()
    if crisis_level is None:
        return {
            "reply": SpecialistReply(
                body=FEEDBACK_UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }
    if crisis_level in CRISIS_ESCALATION_LEVELS:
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


def _storage_segments(
    classification: ClassifyFeedback,
    *,
    message: str,
) -> tuple[tuple[FeedbackAxis, str], ...] | None:
    """Deduplicate storage segments with verbatim excerpts, or ``None`` if invalid."""
    seen: set[FeedbackAxis] = set()
    ordered: list[tuple[FeedbackAxis, str]] = []
    for segment in classification.segments:
        if segment.axis not in FEEDBACK_STORAGE_AXES or segment.axis in seen:
            continue
        excerpt = feedback_excerpt(message=message, excerpt=segment.body)
        if excerpt is None:
            return None
        seen.add(segment.axis)
        ordered.append((segment.axis, excerpt))
    return tuple(ordered)


async def store_or_reject_node(
    state: A5State,
    runtime: Runtime[A5Context],
) -> dict[str, SpecialistReply]:
    """Apply abstention rules or store one anonymous entry per validated segment."""
    existing_reply = state.get("reply")
    if existing_reply is not None:
        attach_run_metadata(agent_id="a5", outcome=ObservabilityOutcome.SKIPPED)
        return {"reply": existing_reply}

    explicit = state["explicit"]
    classification = state.get("classification")
    if classification is None:
        if not explicit:
            attach_run_metadata(agent_id="a5", outcome=ObservabilityOutcome.SKIPPED)
            return {"reply": SpecialistReply(body="", handoff_required=True)}
        attach_run_metadata(agent_id="a5", outcome=ObservabilityOutcome.UNAVAILABLE)
        return {
            "reply": SpecialistReply(
                body=FEEDBACK_UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }

    segments = _storage_segments(classification, message=state["body"])
    if segments is None:
        attach_run_metadata(
            agent_id="a5",
            hostile=classification.hostile,
            outcome=ObservabilityOutcome.UNAVAILABLE,
        )
        return {
            "reply": SpecialistReply(
                body=FEEDBACK_UNAVAILABLE_BODY,
                handoff_required=False,
            )
        }
    if not segments:
        attach_run_metadata(
            agent_id="a5",
            hostile=classification.hostile,
            feedback_axes="",
            outcome=ObservabilityOutcome.SKIPPED,
        )
        if explicit:
            return {
                "reply": SpecialistReply(
                    body=EMPTY_FEEDBACK_BODY,
                    handoff_required=False,
                )
            }
        return {"reply": SpecialistReply(body="", handoff_required=True)}

    for axis, excerpt in segments:
        stored = await runtime.context.feedback_store.add_entry(
            subject_id=runtime.context.subject_id,
            axis=axis,
            body=excerpt,
            hostile=classification.hostile,
        )
        if not isinstance(stored, FeedbackEntryStored):
            attach_run_metadata(
                agent_id="a5",
                hostile=classification.hostile,
                feedback_axes=",".join(axis.value for axis, _ in segments),
                outcome=ObservabilityOutcome.UNAVAILABLE,
            )
            return {
                "reply": SpecialistReply(
                    body=FEEDBACK_UNAVAILABLE_BODY,
                    handoff_required=False,
                )
            }
    axes = ",".join(axis.value for axis, _ in segments)
    if classification.hostile:
        escalation = runtime.context.hostile_escalation
        if escalation is not None:
            await escalation.notify(
                HostileFeedbackNotice(
                    subject_id=runtime.context.subject_id,
                    excerpts=segments,
                )
            )
        attach_run_metadata(
            agent_id="a5",
            hostile=True,
            feedback_axes=axes,
            outcome=ObservabilityOutcome.BLOCKED,
        )
        return {
            "reply": SpecialistReply(
                body=HOSTILE_FEEDBACK_BODY,
                handoff_required=False,
            )
        }
    attach_run_metadata(
        agent_id="a5",
        hostile=False,
        feedback_axes=axes,
        outcome=ObservabilityOutcome.OK,
    )
    return {
        "reply": SpecialistReply(
            body=FEEDBACK_STORED_BODY,
            handoff_required=False,
        )
    }
