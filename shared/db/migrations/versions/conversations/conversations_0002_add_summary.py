"""
@file conversations_0002_add_summary.py
@description 묶음 "대화"의 두 번째 변경 이력 — conversations에 대화 요약과 요약에 들어간 턴의 수를 더합니다.
@module shared.db.migrations.versions.conversations

Revision ID: conversations_0002
Revises: conversations_0001
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "conversations_0002"
down_revision: str | Sequence[str] | None = "conversations_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """conversations에 summary, summarized_turns 열을 더합니다."""
    op.add_column("conversations", sa.Column("summary", sa.Text(), nullable=True))
    op.add_column(
        "conversations",
        sa.Column("summarized_turns", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    """conversations에서 summary, summarized_turns 열을 뺍니다."""
    op.drop_column("conversations", "summarized_turns")
    op.drop_column("conversations", "summary")
