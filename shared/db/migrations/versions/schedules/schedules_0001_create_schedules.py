"""
@file schedules_0001_create_schedules.py
@description 묶음 "예약"의 첫 변경 이력 — schedules 테이블을 만듭니다.
@module shared.db.migrations.versions.schedules

Revision ID: schedules_0001
Revises:
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "schedules_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("schedules",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """schedules 테이블을 만듭니다."""
    op.create_table(
        "schedules",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=100), nullable=False),
        sa.Column("command", sa.Text(), nullable=True),
        sa.Column("repeat", sa.String(length=16), nullable=False),
        sa.Column("at_time", sa.Time(timezone=False), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=True),
        sa.Column(
            "weekdays",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("is_enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("wakes_pc", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("shuts_down_after", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("missed_policy", sa.String(length=8), server_default="skip", nullable=False),
        sa.Column("unattended_grade", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_schedules")),
    )
    op.create_index(
        "ix_schedules_is_enabled_next_run_at",
        "schedules",
        ["is_enabled", "next_run_at"],
        unique=False,
    )


def downgrade() -> None:
    """schedules 테이블을 지웁니다."""
    op.drop_index("ix_schedules_is_enabled_next_run_at", table_name="schedules")
    op.drop_table("schedules")
