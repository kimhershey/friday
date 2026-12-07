"""
@file feedback_0005_add_corrected_tool_call.py
@description 묶음 "피드백과 학습 데이터"의 다섯 번째 변경 이력 — 고친 답과 함께 남기는 올바른 도구 호출(feedback_events.corrected_tool_name, corrected_tool_arguments)을 더합니다(TR-09).
@module shared.db.migrations.versions.feedback

Revision ID: feedback_0005
Revises: feedback_0004
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "feedback_0005"
down_revision: str | Sequence[str] | None = "feedback_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "feedback_events"


def upgrade() -> None:
    """feedback_events에 올바른 도구의 이름과 인자 열을 더합니다."""
    op.add_column(_TABLE, sa.Column("corrected_tool_name", sa.String(length=128), nullable=True))
    op.add_column(
        _TABLE,
        sa.Column(
            "corrected_tool_arguments",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """더한 열을 뺍니다."""
    op.drop_column(_TABLE, "corrected_tool_arguments")
    op.drop_column(_TABLE, "corrected_tool_name")
