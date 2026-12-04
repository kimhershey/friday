"""
@file feedback_0001_create_feedback_events.py
@description 묶음 "피드백과 학습 데이터"의 첫 변경 이력 — 피드백(feedback_events) 테이블을 만듭니다.
@module shared.db.migrations.versions.feedback

Revision ID: feedback_0001
Revises:
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "feedback_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("feedback",)
# 피드백은 대화를 가리키므로, 대화 테이블이 먼저 있어야 합니다.
depends_on: str | Sequence[str] | None = "conversations_0001"


def upgrade() -> None:
    """feedback_events 테이블을 만듭니다."""
    op.create_table(
        "feedback_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("sequence", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("conversation_id", sa.UUID(), nullable=False),
        sa.Column("turn_index", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("corrected_text", sa.Text(), nullable=True),
        sa.Column(
            "reason_tags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("needs_review", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_feedback_events_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feedback_events")),
    )
    op.create_index(
        "ix_feedback_events_conversation_id_turn_index",
        "feedback_events",
        ["conversation_id", "turn_index"],
        unique=False,
    )
    op.create_index(
        "ix_feedback_events_message_id_sequence",
        "feedback_events",
        ["message_id", "sequence"],
        unique=False,
    )


def downgrade() -> None:
    """feedback_events 테이블을 지웁니다."""
    op.drop_index("ix_feedback_events_message_id_sequence", table_name="feedback_events")
    op.drop_index("ix_feedback_events_conversation_id_turn_index", table_name="feedback_events")
    op.drop_table("feedback_events")
