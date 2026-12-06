"""
@file jobs_0002_add_reported_at.py
@description 묶음 "작업"의 두 번째 변경 이력 — 끝난 작업을 사용자에게 알린 시각(jobs.reported_at)을 더합니다(AG-06, VR-12).
@module shared.db.migrations.versions.jobs

Revision ID: jobs_0002
Revises: jobs_0001
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "jobs_0002"
down_revision: str | Sequence[str] | None = "jobs_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "jobs"


def upgrade() -> None:
    """jobs에 알린 시각 열을 더합니다. 이미 끝나 있던 작업은 알린 것으로 적어 뒤늦게 말하지 않게 합니다."""
    op.add_column(_TABLE, sa.Column("reported_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE jobs SET reported_at = finished_at WHERE finished_at IS NOT NULL")


def downgrade() -> None:
    """더한 열을 뺍니다."""
    op.drop_column(_TABLE, "reported_at")
