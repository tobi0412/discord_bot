"""SQLAlchemy ORM models for persistence adapters."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from discord_bot.adapters.persistence.utc_datetime import UtcDateTime


class Base(DeclarativeBase):
    """Declarative base for Alembic metadata."""


class ConfigStoreFieldRow(Base):
    """Current published value for one Config Store field in one subject."""

    __tablename__ = "config_store_fields"

    subject_id: Mapped[str] = mapped_column(primary_key=True)
    field_key: Mapped[str] = mapped_column(primary_key=True)
    value_text: Mapped[str] = mapped_column()
    source_version: Mapped[str] = mapped_column()


class SubjectRegistrationRow(Base):
    """Ops-owned Discord registration for one subject."""

    __tablename__ = "subject_registry"

    subject_id: Mapped[str] = mapped_column(primary_key=True)
    display_name: Mapped[str] = mapped_column()
    guild_id: Mapped[str] = mapped_column(unique=True)
    student_public_channel_id: Mapped[str] = mapped_column()
    teacher_material_channel_id: Mapped[str] = mapped_column()
    teacher_digest_channel_id: Mapped[str] = mapped_column()
    teacher_crisis_channel_id: Mapped[str] = mapped_column()
    student_role_id: Mapped[str] = mapped_column()
    teacher_role_id: Mapped[str] = mapped_column()
    assistant_role_id: Mapped[str] = mapped_column()
    course_timezone: Mapped[str] = mapped_column()
    quiet_hours_start: Mapped[str] = mapped_column()
    quiet_hours_end: Mapped[str] = mapped_column()
    digest_day: Mapped[int] = mapped_column()
    digest_hour: Mapped[int] = mapped_column()


class DmDisambiguationPendingRow(Base):
    """Short-lived pre-subject DM disambiguation state."""

    __tablename__ = "dm_disambiguation_pending"

    user_id: Mapped[str] = mapped_column(primary_key=True)
    original_message: Mapped[str] = mapped_column()
    candidate_subject_ids: Mapped[str] = mapped_column()
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime())


class ConfigStoreFieldHistoryRow(Base):
    """Audit history row for one confirmed Config Store field publication."""

    __tablename__ = "config_store_field_history"

    subject_id: Mapped[str] = mapped_column(primary_key=True)
    field_key: Mapped[str] = mapped_column(primary_key=True)
    source_version: Mapped[str] = mapped_column(primary_key=True)
    value_text: Mapped[str] = mapped_column()
    published_at: Mapped[datetime] = mapped_column(UtcDateTime())


class CrisisCaseRow(Base):
    """Restricted crisis case state, separate from learning memory."""

    __tablename__ = "crisis_cases"

    case_id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column()
    subject_id: Mapped[str] = mapped_column()
    crisis_level: Mapped[str] = mapped_column()
    opened_at: Mapped[datetime] = mapped_column(UtcDateTime())
    thread_ref: Mapped[str | None] = mapped_column(nullable=True)
    active: Mapped[bool] = mapped_column(default=True)
    closed_by_user_id: Mapped[str | None] = mapped_column(nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    safety_hold_until: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class KbMaterialRow(Base):
    """Append-only versioned pedagogical material for one subject."""

    __tablename__ = "kb_materials"

    material_id: Mapped[str] = mapped_column(primary_key=True)
    subject_id: Mapped[str] = mapped_column()
    content_text: Mapped[str] = mapped_column()
    source_label: Mapped[str | None] = mapped_column(nullable=True)
    created_by: Mapped[str] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    source_version: Mapped[str] = mapped_column()


class FeedbackEntryRow(Base):
    """Anonymized voluntary feedback entry; no student identity columns."""

    __tablename__ = "feedback_entries"

    entry_id: Mapped[str] = mapped_column(primary_key=True)
    subject_id: Mapped[str] = mapped_column()
    axis: Mapped[str] = mapped_column()
    body: Mapped[str] = mapped_column()
    hostile: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class FollowUpPreferencesRow(Base):
    """Opt-in proactive follow-up state per student and subject."""

    __tablename__ = "follow_up_preferences"

    user_id: Mapped[str] = mapped_column(primary_key=True)
    subject_id: Mapped[str] = mapped_column(primary_key=True)
    follow_up_enabled: Mapped[bool] = mapped_column(default=True)
    dm_contactable: Mapped[bool] = mapped_column(default=False)
    last_contact_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class CrisisTranscriptAccessAuditRow(Base):
    """Restricted audit of crisis transcript expansion access; no transcript content."""

    __tablename__ = "crisis_transcript_access_audits"

    audit_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column()
    requester_user_id: Mapped[str] = mapped_column()
    requested_at: Mapped[datetime] = mapped_column(UtcDateTime())
    outcome: Mapped[str] = mapped_column()
    message_count: Mapped[int] = mapped_column()


class DigestDeliveryRow(Base):
    """One delivered weekly digest per subject and slot date."""

    __tablename__ = "digest_deliveries"

    subject_id: Mapped[str] = mapped_column(primary_key=True)
    sent_on: Mapped[date] = mapped_column(Date(), primary_key=True)
