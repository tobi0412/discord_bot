"""A5 invocation context, graph state, and structured classification schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel, Field

from discord_bot.domain.feedback import FeedbackAxis
from discord_bot.domain.models import SubjectId
from discord_bot.domain.ports.feedback_store import FeedbackStore
from discord_bot.domain.ports.hostile_feedback_escalation import HostileFeedbackEscalation
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.domain.turn import SpecialistReply


class FeedbackSegment(BaseModel):
    """One axis excerpt carved from the student message."""

    axis: FeedbackAxis
    body: str = Field(description="Verbatim excerpt for this axis only")


class ClassifyFeedback(BaseModel):
    """Classify voluntary feedback without executing a tool.

    Return one segment per applicable storage axis, each with a verbatim
    excerpt of the student text for that axis alone. Use an empty
    ``segments`` list (or only ``not_feedback``) when the message is not
    voluntary course feedback.
    """

    segments: list[FeedbackSegment]
    hostile: bool


@dataclass(frozen=True, slots=True)
class A5Context:
    """Per-invocation isolation key and feedback dependencies."""

    subject_id: SubjectId
    feedback_store: FeedbackStore
    chat_model: BaseChatModel
    safety_classifier: SafetyClassifier
    hostile_escalation: HostileFeedbackEscalation | None = None


class A5State(TypedDict, total=False):
    """Single-turn A5 normalization, classification, and reply state."""

    message: str
    explicit: bool
    body: str
    classification: ClassifyFeedback | None
    reply: SpecialistReply | None
