"""
@file feedback_0002_create_training_samples.py
@description 묶음 "피드백과 학습 데이터"의 두 번째 변경 이력 — 학습 표본(training_samples) 테이블을 만듭니다.
@module shared.db.migrations.versions.feedback

Revision ID: feedback_0002
Revises: feedback_0001
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "feedback_0002"
down_revision: str | Sequence[str] | None = "feedback_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """training_samples 테이블을 만듭니다."""
    op.create_table(
        "training_samples",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("conversation_id", sa.UUID(), nullable=False),
        sa.Column("turn_index", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("decided_by", sa.String(length=8), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("has_correction", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("needs_review", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("exclusion_reason", sa.String(length=16), nullable=True),
        sa.Column("pair_hash", sa.String(length=64), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_training_samples_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_training_samples")),
        sa.UniqueConstraint("message_id", name=op.f("uq_training_samples_message_id")),
    )
    op.create_index(
        "ix_training_samples_status_updated_at",
        "training_samples",
        ["status", "updated_at"],
        unique=False,
    )
    op.create_index(
        "ix_training_samples_pair_hash", "training_samples", ["pair_hash"], unique=False
    )


def downgrade() -> None:
    """training_samples 테이블을 지웁니다."""
    op.drop_index("ix_training_samples_pair_hash", table_name="training_samples")
    op.drop_index("ix_training_samples_status_updated_at", table_name="training_samples")
    op.drop_table("training_samples")
