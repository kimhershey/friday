"""
@file conversations_0004_add_recording.py
@description 묶음 "대화"의 네 번째 변경 이력 — 기록하지 않는 대화의 표시와, 실행 기록의 턴 번호와 입력 전문의 저장 키를 더합니다(TR-07, TR-13).
@module shared.db.migrations.versions.conversations

Revision ID: conversations_0004
Revises: conversations_0003
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "conversations_0004"
down_revision: str | Sequence[str] | None = "conversations_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """conversations에 recorded, turn_traces에 turn_index와 input_key 열을 더합니다."""
    op.add_column(
        "conversations",
        sa.Column("recorded", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column("turn_traces", sa.Column("turn_index", sa.Integer(), nullable=True))
    op.add_column("turn_traces", sa.Column("input_key", sa.String(length=300), nullable=True))


def downgrade() -> None:
    """더한 열을 뺍니다. Data Storage에 남은 입력의 전문은 지우지 않습니다."""
    op.drop_column("turn_traces", "input_key")
    op.drop_column("turn_traces", "turn_index")
    op.drop_column("conversations", "recorded")
