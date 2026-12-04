"""
@file feedback_0004_add_auto_score_columns.py
@description 묶음 "피드백과 학습 데이터"의 네 번째 변경 이력 — 자동 점수의 줄에 적는 자동 신호와 채점 이유(feedback_events.signals, judge_reason)를 더합니다(TR-10).
@module shared.db.migrations.versions.feedback

Revision ID: feedback_0004
Revises: feedback_0003
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "feedback_0004"
down_revision: str | Sequence[str] | None = "feedback_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "feedback_events"


def upgrade() -> None:
    """feedback_events에 signals와 judge_reason 열을 더합니다."""
    op.add_column(
        _TABLE,
        sa.Column(
            "signals",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column(_TABLE, sa.Column("judge_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    """더한 열을 뺍니다."""
    op.drop_column(_TABLE, "judge_reason")
    op.drop_column(_TABLE, "signals")
