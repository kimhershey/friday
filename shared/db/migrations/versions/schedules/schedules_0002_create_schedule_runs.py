"""
@file schedules_0002_create_schedule_runs.py
@description 묶음 "예약"의 둘째 변경 이력 — 예약이 돌아온 기록(schedule_runs) 테이블을 만듭니다.
@module shared.db.migrations.versions.schedules

Revision ID: schedules_0002
Revises: schedules_0001
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "schedules_0002"
down_revision: str | Sequence[str] | None = "schedules_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """schedule_runs 테이블을 만듭니다."""
    op.create_table(
        "schedule_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("schedule_id", sa.UUID(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=100), nullable=False),
        sa.Column("command", sa.Text(), nullable=True),
        sa.Column("unattended_grade", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("shuts_down_after", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("expected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("was_missed", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("resume_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("snooze_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("result_summary", sa.Text(), nullable=True),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["schedule_id"],
            ["schedules.id"],
            name=op.f("fk_schedule_runs_schedule_id_schedules"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_schedule_runs")),
    )
    op.create_index(
        "ix_schedule_runs_status_created_at",
        "schedule_runs",
        ["status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """schedule_runs 테이블을 지웁니다."""
    op.drop_index("ix_schedule_runs_status_created_at", table_name="schedule_runs")
    op.drop_table("schedule_runs")
