"""Crisis case, escalation, and teacher-thread domain types."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisLevel,
    CrisisThreadRef,
    OriginVisibility,
    SubjectId,
    UserId,
)

CRISIS_ESCALATION_LEVELS: frozenset[CrisisLevel] = frozenset(
    {
        CrisisLevel.SELF_HARM_AMBIGUOUS,
        CrisisLevel.SELF_HARM_EXPLICIT,
        CrisisLevel.IMMINENT_RISK,
    }
)

CRISIS_SUPPORT_BODY = (
    "Leí tu mensaje y me importa cómo estás. No puedo acompañarte como lo haría "
    "una persona, así que te pido que hables ahora con alguien de confianza.\n"
    "Si estás en riesgo o necesitás ayuda urgente, comunicate con el servicio de "
    "emergencias de tu zona o con el área de bienestar estudiantil de la facultad."
)

CRISIS_THREAD_EXPAND_DM_COMMAND = "@bot ampliar-historial-dm"
CRISIS_THREAD_CLOSE_COMMAND = "@bot cerrar-caso"

CRISIS_THREAD_COMMANDS_FOOTER = (
    "Comandos en este hilo:\n"
    f"• {CRISIS_THREAD_EXPAND_DM_COMMAND} — historial DM del estudiante\n"
    f"• {CRISIS_THREAD_CLOSE_COMMAND} — cerrar el caso activo"
)


def format_crisis_case_closed_notice(
    *,
    case_id: CrisisCaseId,
    closed_by_user_id: UserId,
    safety_hold_until: datetime,
) -> str:
    """Teacher-facing confirmation posted after a successful case closure."""
    return (
        f"Caso **{case_id}** cerrado correctamente.\n"
        f"Cerrado por: <@{closed_by_user_id}>\n"
        f"Hold de seguridad activo hasta: {safety_hold_until.isoformat()}\n"
        "El seguimiento proactivo permanece en pausa hasta esa fecha."
    )


@dataclass(frozen=True, slots=True)
class CrisisCase:
    """Active crisis case partitioned by user_id + subject_id."""

    case_id: CrisisCaseId
    user_id: UserId
    subject_id: SubjectId
    crisis_level: CrisisLevel
    opened_at: datetime
    thread_ref: CrisisThreadRef | None = None


@dataclass(frozen=True, slots=True)
class CrisisPackage:
    """Teacher-facing crisis package for one escalation event."""

    subject_id: SubjectId
    user_id: UserId
    crisis_level: CrisisLevel
    origin_visibility: OriginVisibility
    occurred_at: datetime
    trigger_message: str
    bot_response: str | None
    session_transcript: str
    case_id: CrisisCaseId | None = None

    def with_case_id(self, case_id: CrisisCaseId) -> CrisisPackage:
        return CrisisPackage(
            subject_id=self.subject_id,
            user_id=self.user_id,
            crisis_level=self.crisis_level,
            origin_visibility=self.origin_visibility,
            occurred_at=self.occurred_at,
            trigger_message=self.trigger_message,
            bot_response=self.bot_response,
            session_transcript=self.session_transcript,
            case_id=case_id,
        )


@dataclass(frozen=True, slots=True)
class CrisisThreadCreated:
    """Teacher crisis thread was created and can be persisted on the case."""

    thread_ref: CrisisThreadRef


@dataclass(frozen=True, slots=True)
class CrisisThreadUpdated:
    """Existing teacher crisis thread received a case update."""

    thread_ref: CrisisThreadRef


@dataclass(frozen=True, slots=True)
class CrisisThreadNotFound:
    """Stored thread reference no longer resolves in Discord."""

    thread_ref: CrisisThreadRef


@dataclass(frozen=True, slots=True)
class GatewayFailed:
    """Crisis gateway operation failed with a stable restricted reason."""

    reason: str


@dataclass(frozen=True, slots=True)
class GatewayUnavailable:
    """Crisis gateway could not run; caller must fail closed."""


CrisisThreadCreationResult = CrisisThreadCreated | GatewayFailed | GatewayUnavailable
CrisisThreadUpdateResult = (
    CrisisThreadUpdated | CrisisThreadNotFound | GatewayFailed | GatewayUnavailable
)


@dataclass(frozen=True, slots=True)
class CrisisThreadCommandRequest:
    """Teacher text command posted inside a teacher crisis thread."""

    thread_ref: CrisisThreadRef
    requester_user_id: UserId
    body: str
    requested_at: datetime


@dataclass(frozen=True, slots=True)
class CrisisDmHistoryMessage:
    """One message fetched from the bot-student DM history for crisis review."""

    occurred_at: datetime
    author_label: str
    content: str


@dataclass(frozen=True, slots=True)
class CrisisDmHistoryFetched:
    """Discord DM history fetch completed; messages may be empty."""

    messages: tuple[CrisisDmHistoryMessage, ...]


CrisisDmHistoryFetchResult = CrisisDmHistoryFetched | GatewayFailed | GatewayUnavailable


@dataclass(frozen=True, slots=True)
class CrisisTranscriptExpansion:
    """DM history expansion to publish back into the same crisis thread."""

    case_id: CrisisCaseId
    subject_id: SubjectId
    user_id: UserId
    requested_by_user_id: UserId
    requested_at: datetime
    messages: tuple[CrisisDmHistoryMessage, ...]


@dataclass(frozen=True, slots=True)
class CrisisTranscriptExpansionPublished:
    """Transcript expansion was posted in the teacher crisis thread."""

    message_count: int


CrisisTranscriptExpansionPublishResult = (
    CrisisTranscriptExpansionPublished | GatewayFailed | GatewayUnavailable
)


@dataclass(frozen=True, slots=True)
class CrisisTranscriptAccessAudit:
    """Restricted audit record for a crisis transcript expansion request."""

    case_id: CrisisCaseId
    requester_user_id: UserId
    requested_at: datetime
    outcome: str
    message_count: int


@dataclass(frozen=True, slots=True)
class CrisisCaseClosureAudit:
    """Restricted audit record for a teacher closing a crisis case."""

    case_id: CrisisCaseId
    closed_by_user_id: UserId
    closed_at: datetime
    safety_hold_until: datetime


@dataclass(frozen=True, slots=True)
class CrisisThreadCommandIgnored:
    """Thread command was not a valid active crisis-thread command."""

    reason: str


@dataclass(frozen=True, slots=True)
class CrisisCaseClosed:
    """Active crisis case was closed and post-closure safety hold was stamped."""

    case_id: CrisisCaseId
    safety_hold_until: datetime


CrisisThreadCommandResult = (
    CrisisThreadCommandIgnored
    | CrisisCaseClosed
    | CrisisTranscriptExpansionPublished
    | GatewayFailed
    | GatewayUnavailable
)


@dataclass(frozen=True, slots=True)
class CrisisEscalationCompleted:
    """Crisis case has a teacher thread reference."""

    thread_ref: CrisisThreadRef


CrisisEscalationResult = CrisisEscalationCompleted | GatewayFailed | GatewayUnavailable
