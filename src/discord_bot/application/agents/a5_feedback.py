"""A5 feedback agent — anonymous voluntary feedback intake."""

from __future__ import annotations

import json
import re

from discord_bot.domain.models import (
    AssistanceMode,
    CrisisLevel,
    FeedbackAxis,
    SpecialistReply,
    SubjectId,
)
from discord_bot.domain.ports.feedback_store import FeedbackEntryStored, FeedbackStore
from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionUnavailable,
)
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassification,
    SafetyClassifier,
)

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
    "Clasificá el mensaje de feedback de un estudiante. Respondé JSON: "
    '{"axis": "cursada|material|asistente|none", "hostile": bool}. '
    "cursada: claridad, ritmo, dificultad percibida. material: apuntes, "
    "ejemplos, consignas. asistente: utilidad y límites del bot. none: el "
    "mensaje no es feedback voluntario de la cursada. hostile=true solo para "
    "odio o ataques personales, no para críticas honestas."
)


class A5FeedbackAgent:
    """Voluntary feedback intake; anonymized by default."""

    def __init__(
        self,
        *,
        feedback_store: FeedbackStore,
        llm_client: LLMClient,
        safety_classifier: SafetyClassifier,
    ) -> None:
        self._feedback_store = feedback_store
        self._llm_client = llm_client
        self._safety_classifier = safety_classifier

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
    ) -> SpecialistReply:
        del assistance_mode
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
        if axis is None:
            if not explicit:
                return SpecialistReply(body="", handoff_required=True)
            axis = FeedbackAxis.CURSADA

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
        completion = await self._llm_client.complete(
            LlmCompletionRequest(
                prompt=body,
                system=_CLASSIFY_SYSTEM,
                logical_caller="a5.feedback_classification",
            )
        )
        if isinstance(completion, LlmCompletionUnavailable):
            return (None, False)
        try:
            payload = json.loads(completion.content)
        except json.JSONDecodeError:
            return (None, False)
        if not isinstance(payload, dict):
            return (None, False)
        hostile = payload.get("hostile") is True
        raw_axis = payload.get("axis")
        if not isinstance(raw_axis, str):
            return (None, hostile)
        try:
            return (FeedbackAxis(raw_axis), hostile)
        except ValueError:
            return (None, hostile)
