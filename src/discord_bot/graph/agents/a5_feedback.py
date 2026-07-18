"""A5 feedback agent — anonymous voluntary feedback intake."""

from __future__ import annotations

import re

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict

from discord_bot.domain.models import (
    AssistanceMode,
    CrisisLevel,
    FeedbackAxis,
    SpecialistReply,
    SubjectId,
    ValidatedCode,
)
from discord_bot.domain.ports.feedback_store import FeedbackEntryStored, FeedbackStore
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassification,
    SafetyClassifier,
)
from discord_bot.graph.tool_calling import invoke_tool_model, validated_tool_arguments

FEEDBACK_STORED_BODY = (
    "¡Gracias por tu feedback! Lo guardé de forma anónima para la cátedra. "
    "No queda asociado a tu usuario."
)

HOSTILE_FEEDBACK_BODY = (
    "Registré tu mensaje, pero los ataques personales no se incluyen en el "
    "resumen de feedback y se derivan a la autoridad configurada. Si querés que "
    "tu crítica llegue a la cátedra, reformulala sobre la cursada, el material "
    "o el asistente."
)

FEEDBACK_UNAVAILABLE_BODY = (
    "No pude guardar tu feedback en este momento. Volvé a intentarlo más tarde."
)

EMPTY_FEEDBACK_BODY = (
    "Contame qué te gustaría comentar sobre la cursada, el material o el "
    "asistente y lo guardo de forma anónima."
)

_FEEDBACK_PREFIX = re.compile(r"^/feedback\b\s*", re.IGNORECASE)

_CLASSIFY_SYSTEM = (
    "Clasificá el mensaje de feedback de un estudiante usando classify_feedback. "
    "cursada: claridad, ritmo, dificultad percibida. material: apuntes, "
    "ejemplos, consignas. asistente: utilidad y límites del bot. not_feedback: el "
    "mensaje no es feedback voluntario de la cursada. hostile=true solo para "
    "odio o ataques personales, no para críticas honestas."
)


class ClassifyFeedback(BaseModel):
    """Classify voluntary feedback without storing it."""

    model_config = ConfigDict(title="classify_feedback")

    axis: FeedbackAxis
    hostile: bool


class A5FeedbackAgent:
    """Voluntary feedback intake; anonymized by default."""

    def __init__(
        self,
        *,
        feedback_store: FeedbackStore,
        chat_model: BaseChatModel,
        safety_classifier: SafetyClassifier,
    ) -> None:
        self._feedback_store = feedback_store
        self._chat_model = chat_model
        self._safety_classifier = safety_classifier

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        del assistance_mode, validated_code
        explicit = bool(_FEEDBACK_PREFIX.search(message))
        body = _FEEDBACK_PREFIX.sub("", message).strip()
        if not body:
            return SpecialistReply(body=EMPTY_FEEDBACK_BODY, handoff_required=False)

        safety = await self._safety_classifier.classify(message=body)
        if (
            not isinstance(safety, SafetyClassification)
            or safety.crisis_level is not CrisisLevel.NONE
        ):
            return SpecialistReply(body=FEEDBACK_UNAVAILABLE_BODY, handoff_required=False)

        axis, hostile = await self._classify(body)
        if axis is FeedbackAxis.NOT_FEEDBACK:
            if explicit:
                return SpecialistReply(body=EMPTY_FEEDBACK_BODY, handoff_required=False)
            return SpecialistReply(body="", handoff_required=True)
        if axis is None:
            if not explicit:
                return SpecialistReply(body="", handoff_required=True)
            return SpecialistReply(body=FEEDBACK_UNAVAILABLE_BODY, handoff_required=False)

        stored = await self._feedback_store.add_entry(
            subject_id=subject_id,
            axis=axis,
            body=body,
            hostile=hostile,
        )
        if not isinstance(stored, FeedbackEntryStored):
            return SpecialistReply(body=FEEDBACK_UNAVAILABLE_BODY, handoff_required=False)
        if hostile:
            return SpecialistReply(body=HOSTILE_FEEDBACK_BODY, handoff_required=False)
        return SpecialistReply(body=FEEDBACK_STORED_BODY, handoff_required=False)

    async def _classify(self, body: str) -> tuple[FeedbackAxis | None, bool]:
        message = await invoke_tool_model(
            model=self._chat_model,
            tools=(ClassifyFeedback,),
            tool_choice="classify_feedback",
            messages=(
                SystemMessage(content=_CLASSIFY_SYSTEM),
                HumanMessage(content=body),
            ),
        )
        classification = validated_tool_arguments(
            message,
            tool_name="classify_feedback",
            schema=ClassifyFeedback,
        )
        if classification is None:
            return (None, False)
        return (classification.axis, classification.hostile)
