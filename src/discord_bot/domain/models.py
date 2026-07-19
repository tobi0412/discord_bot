"""Shared domain identifiers and cross-cutting enums."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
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
ConfigUpdateDraftId = NewType("ConfigUpdateDraftId", str)
KbMaterialId = NewType("KbMaterialId", str)
KbChunkId = NewType("KbChunkId", str)
FeedbackEntryId = NewType("FeedbackEntryId", str)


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


class TerminalKind(StrEnum):
    """Cause carried into the turn graph's single hard fail-closed terminal.

    Every hard failure converges on the ``fail_closed`` node with one of these set; the
    turn stops before publish and saves no STM. An unforeseen node raise is caught in-band
    by a uniform per-node guard (the graph layer's ``_fail_closed_guard``) that routes it
    here rather than letting it escape the graph.
    """

    SAFETY_UNAVAILABLE = "safety_unavailable"
    UNFORESEEN_CRASH = "unforeseen_crash"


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
