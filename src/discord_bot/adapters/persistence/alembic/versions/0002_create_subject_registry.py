"""Create subject_registry table."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_subject_registry"
down_revision: str | Sequence[str] | None = "0001_config_fields"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.create_table(
        "subject_registry",
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("guild_id", sa.String(), nullable=False),
        sa.Column("student_public_channel_id", sa.String(), nullable=False),
        sa.Column("teacher_material_channel_id", sa.String(), nullable=False),
        sa.Column("teacher_digest_channel_id", sa.String(), nullable=False),
        sa.Column("teacher_crisis_channel_id", sa.String(), nullable=False),
        sa.Column("student_role_id", sa.String(), nullable=False),
        sa.Column("teacher_role_id", sa.String(), nullable=False),
        sa.Column("assistant_role_id", sa.String(), nullable=False),
        sa.Column("course_timezone", sa.String(), nullable=False),
        sa.Column("quiet_hours_start", sa.String(), nullable=False),
        sa.Column("quiet_hours_end", sa.String(), nullable=False),
        sa.Column("digest_day", sa.Integer(), nullable=False),
        sa.Column("digest_hour", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("subject_id"),
        sa.UniqueConstraint("guild_id"),
    )


def downgrade() -> None:
    """Revert revision."""
    op.drop_table("subject_registry")
