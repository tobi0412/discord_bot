"""Per-turn context, specialist routing, and input-extraction domain types."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from discord_bot.domain.models import (
    AssistanceMode,
    DiscordChannelId,
    DiscordSurface,
    GuildId,
    OriginVisibility,
    ParticipantRole,
    SubjectId,
    UserId,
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
    channel_id: DiscordChannelId | None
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
    inbound_message_id: str | None = None


@dataclass(frozen=True, slots=True)
class SpecialistReply:
    """One publishable fragment from one specialist sub-task."""

    body: str
    handoff_required: bool
    requested_assistance_mode: AssistanceMode | None = None
    proposed_memory_topic: str | None = None


AgentResult = SpecialistReply
