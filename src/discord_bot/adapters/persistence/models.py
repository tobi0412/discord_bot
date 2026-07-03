"""SQLAlchemy ORM models for persistence adapters."""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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
