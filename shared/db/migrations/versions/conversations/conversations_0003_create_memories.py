"""
@file conversations_0003_create_memories.py
@description 묶음 "대화"의 세 번째 변경 이력 — 장기 기억(memories) 테이블을 만듭니다.
@module shared.db.migrations.versions.conversations

Revision ID: conversations_0003
Revises: conversations_0002
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "conversations_0003"
down_revision: str | Sequence[str] | None = "conversations_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """memories 테이블과 색인을 만듭니다."""
    op.create_table(
        "memories",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("trust", sa.String(length=16), nullable=False),
        sa.Column("origin", sa.String(length=200), nullable=True),
        sa.Column("conversation_id", sa.UUID(), nullable=True),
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
            name=op.f("fk_memories_conversation_id_conversations"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memories")),
    )
    op.create_index("uq_memories_text_lower", "memories", [sa.text("lower(text)")], unique=True)
    op.create_index("ix_memories_created_at", "memories", ["created_at"], unique=False)


def downgrade() -> None:
    """memories 테이블을 지웁니다."""
    op.drop_index("ix_memories_created_at", table_name="memories")
    op.drop_index("uq_memories_text_lower", table_name="memories")
    op.drop_table("memories")
