"""Discord gateway for the student /feedback slash command."""

from __future__ import annotations

from datetime import UTC, datetime

from discord_bot.domain.models import (
    CRISIS_ESCALATION_LEVELS,
    CRISIS_SUPPORT_BODY,
    CrisisPackage,
    GuildId,
    OriginVisibility,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.feedback_intake import FeedbackIntake
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassificationUnavailable,
    SafetyClassifier,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry

FEEDBACK_UNREGISTERED_REPLY = (
    "Este servidor no está registrado para ninguna materia; no puedo recibir tu feedback aquí."
)
FEEDBACK_EMPTY_REPLY = (
    "Contame qué te gustaría comentar sobre la cursada, el material o el "
    "asistente y lo guardo de forma anónima."
)
FEEDBACK_UNAVAILABLE_REPLY = (
    "No pude guardar tu feedback en este momento. Volvé a intentarlo más tarde."
)

_FEEDBACK_COMMAND_PREFIX = "/feedback "


class FeedbackCommandGateway:
    """Handle student /feedback slash commands outside the student turn graph."""

    def __init__(
        self,
        *,
        subject_registry: SubjectRegistry,
        safety_classifier: SafetyClassifier,
        crisis_escalation: CrisisEscalation,
        feedback_intake: FeedbackIntake,
    ) -> None:
        self._subject_registry = subject_registry
        self._safety_classifier = safety_classifier
        self._crisis_escalation = crisis_escalation
        self._feedback_intake = feedback_intake

    async def handle_feedback(
        self,
        *,
        guild_id: str | None,
        user_id: str,
        message: str,
    ) -> str:
        subject_id = await self._resolve_subject(guild_id)
        if subject_id is None:
            return FEEDBACK_UNREGISTERED_REPLY

        body = message.strip()
        if not body:
            return FEEDBACK_EMPTY_REPLY

        safety = await self._safety_classifier.classify(message=body)
        if isinstance(safety, SafetyClassificationUnavailable):
            return FEEDBACK_UNAVAILABLE_REPLY

        if safety.crisis_level in CRISIS_ESCALATION_LEVELS:
            await self._crisis_escalation.escalate(
                CrisisPackage(
                    subject_id=subject_id,
                    user_id=UserId(user_id),
                    crisis_level=safety.crisis_level,
                    origin_visibility=OriginVisibility.PUBLIC,
                    occurred_at=datetime.now(UTC),
                    trigger_message=body,
                    bot_response=CRISIS_SUPPORT_BODY,
                    session_transcript=body,
                )
            )
            return CRISIS_SUPPORT_BODY

        reply = await self._feedback_intake.handle(
            subject_id=subject_id,
            message=f"{_FEEDBACK_COMMAND_PREFIX}{body}",
        )
        if not reply.body:
            return FEEDBACK_UNAVAILABLE_REPLY
        return reply.body

    async def _resolve_subject(self, guild_id: str | None) -> SubjectId | None:
        if guild_id is None:
            return None
        return await self._subject_registry.subject_for_guild(GuildId(guild_id))
