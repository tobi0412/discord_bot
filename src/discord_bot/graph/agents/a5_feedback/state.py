"""A5 invocation context, graph state, and structured classification schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel, ConfigDict

from discord_bot.domain.feedback import FeedbackAxis
from discord_bot.domain.models import SubjectId
from discord_bot.domain.ports.feedback_store import FeedbackStore
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.domain.turn import SpecialistReply


class ClassifyFeedback(BaseModel):
    """Classify voluntary feedback without executing a tool."""

    model_config = ConfigDict(title="classify_feedback")

    axis: FeedbackAxis
    hostile: bool


@dataclass(frozen=True, slots=True)
class A5Context:
    """Per-invocation isolation key and feedback dependencies."""

    subject_id: SubjectId
    feedback_store: FeedbackStore
    chat_model: BaseChatModel
    safety_classifier: SafetyClassifier


class A5State(TypedDict, total=False):
    """Single-turn A5 normalization, classification, and reply state."""

    message: str
    explicit: bool
    body: str
    classification: ClassifyFeedback | None
    reply: SpecialistReply | None
