"""Config Store fields, teacher ingest, and A6 draft confirmation types."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.models import (
    AssistanceMode,
    ConfigUpdateDraftId,
    DiscordSurface,
    ParticipantRole,
    SourceVersion,
    SubjectId,
    UserId,
)


class ConfigStoreField(StrEnum):
    DATES = "dates"
    RULES = "rules"
    MODALITY = "modality"
    ACTIVE_EVALUABLES = "active_evaluables"


class AdminDeferReason(StrEnum):
    PERSONAL_ADMIN_CASE = "personal_admin_case"
    OUT_OF_SCOPE = "out_of_scope"
    UNKNOWN = "unknown"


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

    def published(self) -> tuple[ConfigStoreFieldValue, SourceVersion] | None:
        return (self.value, self.source_version)


@dataclass(frozen=True, slots=True)
class ConfigStoreFieldUnavailable:
    """No row exists for the requested subject and Config Store field."""

    def published(self) -> tuple[ConfigStoreFieldValue, SourceVersion] | None:
        return None


ConfigStoreFieldResult = ConfigStoreFieldAvailable | ConfigStoreFieldUnavailable


class TeacherCommand(StrEnum):
    ACTUALIZAR_CATEDRA = "actualizar_catedra"
    INCORPORAR_MATERIAL = "incorporar_material"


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
