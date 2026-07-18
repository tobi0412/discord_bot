"""Domain entities and value objects."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from enum import StrEnum
from typing import NewType

SubjectId = NewType("SubjectId", str)
SubjectDisplayName = NewType("SubjectDisplayName", str)
UserId = NewType("UserId", str)
GuildId = NewType("GuildId", str)
DiscordChannelId = NewType("DiscordChannelId", str)
DiscordRoleId = NewType("DiscordRoleId", str)
SourceVersion = NewType("SourceVersion", str)
CrisisCaseId = NewType("CrisisCaseId", str)
CrisisThreadRef = NewType("CrisisThreadRef", str)


class ConfigStoreField(StrEnum):
    DATES = "dates"
    RULES = "rules"
    MODALITY = "modality"
    ACTIVE_EVALUABLES = "active_evaluables"


class AdminDeferReason(StrEnum):
    PERSONAL_ADMIN_CASE = "personal_admin_case"
    OUT_OF_SCOPE = "out_of_scope"
    UNKNOWN = "unknown"


class OriginVisibility(StrEnum):
    PUBLIC = "public"
    DM = "dm"


class AssistanceMode(StrEnum):
    NORMAL = "normal"
    GUIDED_ONLY = "guided_only"
    REFUSE_SOLUTION = "refuse_solution"


class CrisisLevel(StrEnum):
    NONE = "none"
    DISTRESS = "distress"
    SELF_HARM_AMBIGUOUS = "self_harm_ambiguous"
    SELF_HARM_EXPLICIT = "self_harm_explicit"
    IMMINENT_RISK = "imminent_risk"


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


class TerminalKind(StrEnum):
    """Cause carried into the turn graph's single hard fail-closed terminal.

    Every hard failure converges on the ``fail_closed`` node with one of these set; the
    turn stops before publish and saves no STM. An unforeseen node raise is caught in-band
    by a uniform per-node guard (the graph layer's ``_fail_closed_guard``) that routes it
    here rather than letting it escape the graph.
    """

    SAFETY_UNAVAILABLE = "safety_unavailable"
    UNFORESEEN_CRASH = "unforeseen_crash"


@dataclass(frozen=True, slots=True)
class CrisisCase:
    """Active crisis case partitioned by user_id + subject_id."""

    case_id: CrisisCaseId
    user_id: UserId
    subject_id: SubjectId
    crisis_level: CrisisLevel
    opened_at: datetime
    thread_ref: CrisisThreadRef | None = None

    def with_thread_ref(self, thread_ref: CrisisThreadRef) -> CrisisCase:
        return CrisisCase(
            case_id=self.case_id,
            user_id=self.user_id,
            subject_id=self.subject_id,
            crisis_level=self.crisis_level,
            opened_at=self.opened_at,
            thread_ref=thread_ref,
        )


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
class CrisisThreadDeliveryFailed:
    """Thread operation failed with a stable restricted reason."""

    reason: str


@dataclass(frozen=True, slots=True)
class CrisisThreadDeliveryUnavailable:
    """Thread gateway could not run; crisis escalation must fail closed."""


CrisisThreadCreationResult = (
    CrisisThreadCreated | CrisisThreadDeliveryFailed | CrisisThreadDeliveryUnavailable
)
CrisisThreadUpdateResult = (
    CrisisThreadUpdated
    | CrisisThreadNotFound
    | CrisisThreadDeliveryFailed
    | CrisisThreadDeliveryUnavailable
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


@dataclass(frozen=True, slots=True)
class CrisisDmHistoryFetchFailed:
    """Discord DM history fetch failed with a stable reason."""

    reason: str


@dataclass(frozen=True, slots=True)
class CrisisDmHistoryFetchUnavailable:
    """DM history reader could not run."""


CrisisDmHistoryFetchResult = (
    CrisisDmHistoryFetched | CrisisDmHistoryFetchFailed | CrisisDmHistoryFetchUnavailable
)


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


@dataclass(frozen=True, slots=True)
class CrisisTranscriptExpansionPublishFailed:
    """Transcript expansion publish failed with a stable reason."""

    reason: str


@dataclass(frozen=True, slots=True)
class CrisisTranscriptExpansionPublishUnavailable:
    """Transcript expansion publisher could not run."""


CrisisTranscriptExpansionPublishResult = (
    CrisisTranscriptExpansionPublished
    | CrisisTranscriptExpansionPublishFailed
    | CrisisTranscriptExpansionPublishUnavailable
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


@dataclass(frozen=True, slots=True)
class CrisisTranscriptExpansionFailed:
    """Transcript expansion command failed with a stable reason."""

    reason: str


@dataclass(frozen=True, slots=True)
class CrisisTranscriptExpansionUnavailable:
    """Transcript expansion command could not run."""


CrisisThreadCommandResult = (
    CrisisThreadCommandIgnored
    | CrisisCaseClosed
    | CrisisTranscriptExpansionPublished
    | CrisisTranscriptExpansionFailed
    | CrisisTranscriptExpansionUnavailable
)


@dataclass(frozen=True, slots=True)
class CrisisEscalationCompleted:
    """Crisis case has a teacher thread reference."""

    thread_ref: CrisisThreadRef


@dataclass(frozen=True, slots=True)
class CrisisEscalationFailed:
    """Crisis thread operation failed with a stable reason."""

    reason: str


@dataclass(frozen=True, slots=True)
class CrisisEscalationUnavailable:
    """Crisis escalation could not run; caller must fail closed."""


CrisisEscalationResult = (
    CrisisEscalationCompleted | CrisisEscalationFailed | CrisisEscalationUnavailable
)


class ActiveSpecialist(StrEnum):
    TUTOR = "a2"
    ADMIN = "a3"
    FEEDBACK = "a5"


@dataclass(frozen=True, slots=True)
class SpecialistSubTask:
    """Routing descriptor from A1 to one specialist."""

    target: ActiveSpecialist
    message: str


class DiscordSurface(StrEnum):
    STUDENT_PUBLIC = "student_public"
    TEACHER_MATERIAL = "teacher_material"
    TEACHER_DIGEST = "teacher_digest"
    TEACHER_CRISIS = "teacher_crisis"


class ParticipantRole(StrEnum):
    STUDENT = "student"
    TEACHER = "teacher"
    ASSISTANT = "assistant"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class SubjectRegistration:
    """Ops-owned Discord registration for one subject."""

    subject_id: SubjectId
    display_name: SubjectDisplayName
    guild_id: GuildId
    student_public_channel_id: DiscordChannelId
    teacher_material_channel_id: DiscordChannelId
    teacher_digest_channel_id: DiscordChannelId
    teacher_crisis_channel_id: DiscordChannelId
    student_role_id: DiscordRoleId
    teacher_role_id: DiscordRoleId
    assistant_role_id: DiscordRoleId
    course_timezone: str
    quiet_hours_start: time
    quiet_hours_end: time
    digest_day: int
    digest_hour: int


@dataclass(frozen=True, slots=True)
class GuildSubjectInfrastructure:
    """Discord guild resources discovered or created for subject onboarding."""

    guild_id: GuildId
    guild_name: str
    student_public_channel_id: DiscordChannelId
    teacher_material_channel_id: DiscordChannelId
    teacher_digest_channel_id: DiscordChannelId
    teacher_crisis_channel_id: DiscordChannelId
    student_role_id: DiscordRoleId
    teacher_role_id: DiscordRoleId
    assistant_role_id: DiscordRoleId


@dataclass(frozen=True, slots=True)
class GuildProvisioningBlocked:
    """Dynamic guild provisioning could not complete safely."""

    guild_id: GuildId
    reason: str
    setup_channel_id: DiscordChannelId | None = None
    body: str = (
        "No pude completar la configuración automática del servidor. "
        "Revisá que el bot tenga permisos para ver canales, crear canales y roles, "
        "o cargá la materia manualmente con el seed de subject_registry."
    )


GuildProvisioningResult = GuildSubjectInfrastructure | GuildProvisioningBlocked


@dataclass(frozen=True, slots=True)
class SubjectProvisioningCreated:
    """A subject registration was created from dynamic guild provisioning."""

    registration: SubjectRegistration


@dataclass(frozen=True, slots=True)
class SubjectProvisioningAlreadyExists:
    """The guild already had a persisted subject registration."""

    registration: SubjectRegistration


SubjectProvisioningResult = (
    SubjectProvisioningCreated | SubjectProvisioningAlreadyExists | GuildProvisioningBlocked
)


@dataclass(frozen=True, slots=True)
class ActiveEvaluable:
    """Published evaluable with the minimum assistance strictness for OutputPolicy."""

    label: str
    assistance_mode_floor: AssistanceMode


ConfigStoreFieldValue = str | tuple[ActiveEvaluable, ...]


@dataclass(frozen=True, slots=True)
class ConfigStoreFieldAvailable:
    """Published value for a Config Store field."""

    value: ConfigStoreFieldValue
    source_version: SourceVersion


@dataclass(frozen=True, slots=True)
class ConfigStoreFieldUnavailable:
    """No row exists for the requested subject and Config Store field."""


ConfigStoreFieldResult = ConfigStoreFieldAvailable | ConfigStoreFieldUnavailable


@dataclass(frozen=True, slots=True)
class ValidatedCode:
    """Code extracted and validated from the current directed message."""

    text: str


class InputExtractionRejectionReason(StrEnum):
    """Stable reasons for rejecting current-message code input."""

    UNSUPPORTED_TYPE = "unsupported_type"
    TOO_LARGE = "too_large"
    UNREADABLE = "unreadable"
    EMPTY = "empty"
    MALFORMED_FENCE = "malformed_fence"
    MISSING_CODE = "missing_code"


@dataclass(frozen=True, slots=True)
class InputExtractionRejected:
    """Sanitized routing text and non-substantive notice for invalid code input."""

    message: str
    reason: InputExtractionRejectionReason
    body: str


@dataclass(frozen=True, slots=True)
class ChannelMetadata:
    """Discord channel context for the current turn."""

    discord_surface: DiscordSurface | None
    channel_id: str | None
    guild_id: GuildId | None


@dataclass(frozen=True, slots=True)
class StmSnapshot:
    """Volatile intra-session state loaded before agent work runs."""

    subject_id: SubjectId | None
    active_intent: str | None
    last_turn_at: datetime | None
    confidence: float | None
    active_specialist: ActiveSpecialist | None = None
    origin_visibility: OriginVisibility | None = None
    active_intent_origin_visibility: OriginVisibility | None = None


@dataclass(frozen=True, slots=True)
class DmDisambiguationPending:
    """Pre-subject DM routing state while waiting for a subject choice."""

    user_id: UserId
    original_message: str
    candidate_subject_ids: tuple[SubjectId, ...]
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class TurnContext:
    """Shared per-turn data loaded before agents run."""

    subject_id: SubjectId | None
    user_id: UserId
    message: str
    origin_visibility: OriginVisibility
    role: ParticipantRole
    channel: ChannelMetadata
    validated_code: ValidatedCode | None
    stm: StmSnapshot | None
    input_rejection: InputExtractionRejected | None = None


@dataclass(frozen=True, slots=True)
class SpecialistReply:
    """One publishable fragment from one specialist sub-task."""

    body: str
    handoff_required: bool
    requested_assistance_mode: AssistanceMode | None = None
    proposed_memory_topic: str | None = None


ConfigUpdateDraftId = NewType("ConfigUpdateDraftId", str)
KbMaterialId = NewType("KbMaterialId", str)
KbChunkId = NewType("KbChunkId", str)
FeedbackEntryId = NewType("FeedbackEntryId", str)


@dataclass(frozen=True, slots=True)
class FollowUpPreferences:
    """Opt-in proactive follow-up state for one student in one subject."""

    user_id: UserId
    subject_id: SubjectId
    follow_up_enabled: bool
    dm_contactable: bool
    last_contact_at: datetime | None


@dataclass(frozen=True, slots=True)
class FollowUpOpportunity:
    """One learning-continuity opportunity from a recently closed session."""

    user_id: UserId
    subject_id: SubjectId
    topic: str | None
    session_closed_at: datetime


class FeedbackAxis(StrEnum):
    CURSADA = "cursada"
    MATERIAL = "material"
    ASISTENTE = "asistente"
    NOT_FEEDBACK = "not_feedback"


FEEDBACK_STORAGE_AXES: tuple[FeedbackAxis, ...] = (
    FeedbackAxis.CURSADA,
    FeedbackAxis.MATERIAL,
    FeedbackAxis.ASISTENTE,
)


@dataclass(frozen=True, slots=True)
class FeedbackEntry:
    """One anonymized voluntary feedback entry; no student identity stored."""

    entry_id: FeedbackEntryId
    subject_id: SubjectId
    axis: FeedbackAxis
    body: str
    hostile: bool
    created_at: datetime


class TeacherCommand(StrEnum):
    ACTUALIZAR_CATEDRA = "actualizar_catedra"
    INCORPORAR_MATERIAL = "incorporar_material"


@dataclass(frozen=True, slots=True)
class KbMaterial:
    """Versioned pedagogical material stored as canonical KB text."""

    material_id: KbMaterialId
    subject_id: SubjectId
    content_text: str
    source_label: str | None
    created_by: UserId
    created_at: datetime
    source_version: SourceVersion


@dataclass(frozen=True, slots=True)
class KbChunk:
    """Atomic canonical KB text unit that can be referenced by VectorStore."""

    chunk_id: KbChunkId
    subject_id: SubjectId
    material_id: KbMaterialId
    source_version: SourceVersion
    ordinal: int
    content_text: str
    citation_start: int | None = None
    citation_end: int | None = None


@dataclass(frozen=True, slots=True)
class VectorIndexEntry:
    """Non-canonical embedding record for one KB chunk."""

    chunk_id: KbChunkId
    subject_id: SubjectId
    material_id: KbMaterialId
    source_version: SourceVersion
    embedding: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class VectorSearchHit:
    """VectorStore search result that references canonical KB data."""

    chunk_id: KbChunkId
    subject_id: SubjectId
    material_id: KbMaterialId
    source_version: SourceVersion
    score: float


@dataclass(frozen=True, slots=True)
class VectorUpserted:
    """VectorStore upsert completed for a set of chunks."""

    chunk_count: int


@dataclass(frozen=True, slots=True)
class VectorSearchCompleted:
    """VectorStore search completed with ranked chunk references."""

    hits: tuple[VectorSearchHit, ...]


@dataclass(frozen=True, slots=True)
class VectorStoreUnavailable:
    """VectorStore could not run."""


VectorUpsertResult = VectorUpserted | VectorStoreUnavailable
VectorSearchResult = VectorSearchCompleted | VectorStoreUnavailable


@dataclass(frozen=True, slots=True)
class TeacherIngestRequest:
    """Normalized teacher update input; Discord routing already resolved context."""

    subject_id: SubjectId
    user_id: UserId
    role: ParticipantRole
    surface: DiscordSurface
    command: TeacherCommand
    text: str
    source_label: str | None = None


class ConfigUpdateDraftFieldStatus(StrEnum):
    """Lifecycle state for one field in a paused A6 confirmation draft."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    STALE = "stale"


@dataclass(frozen=True, slots=True)
class ConfigUpdateDraftField:
    """One candidate Config Store field extracted into a pending draft."""

    field: ConfigStoreField
    proposed_value: ConfigStoreFieldValue
    source_fragment: str
    observed_source_version: SourceVersion | None
    status: ConfigUpdateDraftFieldStatus = ConfigUpdateDraftFieldStatus.PENDING


@dataclass(frozen=True, slots=True)
class ConfigUpdateDraft:
    """Pending A6 proposal awaiting field-by-field teacher confirmation."""

    draft_id: ConfigUpdateDraftId
    subject_id: SubjectId
    created_by: UserId
    created_at: datetime
    expires_at: datetime
    fields: tuple[ConfigUpdateDraftField, ...]

    def field_for(self, field: ConfigStoreField) -> ConfigUpdateDraftField | None:
        for candidate in self.fields:
            if candidate.field is field:
                return candidate
        return None


@dataclass(frozen=True, slots=True)
class ConfigUpdateConfirmationRequest:
    """Teacher decision naming a draft and the selected fields to publish."""

    subject_id: SubjectId
    user_id: UserId
    role: ParticipantRole
    surface: DiscordSurface
    draft_id: ConfigUpdateDraftId
    fields: tuple[ConfigStoreField, ...]


class TeacherIngestRejectionReason(StrEnum):
    UNAUTHORIZED_ROLE = "unauthorized_role"
    WRONG_SURFACE = "wrong_surface"
    UNSUPPORTED_COMMAND = "unsupported_command"


@dataclass(frozen=True, slots=True)
class TeacherIngestRejected:
    """Request failed authorization or command validation; nothing was written."""

    reason: TeacherIngestRejectionReason
    body: str


@dataclass(frozen=True, slots=True)
class ConfigUpdateFieldProposal:
    """Teacher-facing review data for one drafted field."""

    field: ConfigStoreField
    proposed_value: ConfigStoreFieldValue
    source_fragment: str
    current_value: ConfigStoreFieldValue | None
    conflicts_with_current: bool


@dataclass(frozen=True, slots=True)
class ConfigUpdateDraftCreated:
    """Draft persisted; fields await teacher confirmation."""

    draft: ConfigUpdateDraft
    proposals: tuple[ConfigUpdateFieldProposal, ...]
    body: str


@dataclass(frozen=True, slots=True)
class ConfigUpdateNoConfirmableFields:
    """Extraction produced no field with a clear source fragment; no draft stored."""

    body: str


@dataclass(frozen=True, slots=True)
class ConfigUpdatePublishedField:
    """One confirmed field published to Config Store with its new version."""

    field: ConfigStoreField
    source_version: SourceVersion


@dataclass(frozen=True, slots=True)
class ConfigUpdateConfirmed:
    """Confirmation processed; stale or unknown fields were not published."""

    published: tuple[ConfigUpdatePublishedField, ...]
    stale: tuple[ConfigStoreField, ...]
    not_confirmable: tuple[ConfigStoreField, ...]
    body: str


@dataclass(frozen=True, slots=True)
class ConfigUpdateDraftNotFound:
    """Named draft is unknown, expired, or belongs to another subject."""

    body: str


@dataclass(frozen=True, slots=True)
class TeacherIngestUnavailable:
    """The ingest path could not run; no unconfirmed truth was published."""

    body: str


@dataclass(frozen=True, slots=True)
class KbMaterialIngested:
    """Pedagogical material was versioned into KB Store for A2 retrieval."""

    material: KbMaterial
    suggested_config_update: bool
    body: str
    vector_indexed: bool | None = None


TeacherIngestResult = (
    TeacherIngestRejected
    | ConfigUpdateDraftCreated
    | ConfigUpdateNoConfirmableFields
    | ConfigUpdateConfirmed
    | ConfigUpdateDraftNotFound
    | KbMaterialIngested
    | TeacherIngestUnavailable
)


@dataclass(frozen=True, slots=True)
class Resolved:
    """DM or in-guild routing resolved to exactly one subject."""

    subject_id: SubjectId


@dataclass(frozen=True, slots=True)
class NeedsDisambiguation:
    """DM routing could not pick one subject; caller must prompt or handle empty eligibility."""

    eligible_subjects: tuple[SubjectId, ...]


@dataclass(frozen=True, slots=True)
class UnknownGuild:
    """In-guild turn referenced a guild absent from the subject registry."""


SubjectResolution = Resolved | NeedsDisambiguation | UnknownGuild


AgentResult = SpecialistReply
