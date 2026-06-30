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
