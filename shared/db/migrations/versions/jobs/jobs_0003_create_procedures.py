"""
@file jobs_0003_create_procedures.py
@description 묶음 "작업"의 세 번째 변경 이력 — 이름을 붙여 저장한 절차(procedures) 테이블을 만듭니다(AG-07).
@module shared.db.migrations.versions.jobs

Revision ID: jobs_0003
Revises: jobs_0002
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "jobs_0003"
down_revision: str | Sequence[str] | None = "jobs_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "procedures"


def upgrade() -> None:
    """procedures 테이블을 만듭니다. 이름을 견주는 값은 하나씩만 둡니다."""
    op.create_table(
        _TABLE,
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("name_key", sa.String(length=40), nullable=False),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("run_count", sa.Integer(), server_default="0", nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_procedures")),
        sa.UniqueConstraint("name_key", name=op.f("uq_procedures_name_key")),
    )


def downgrade() -> None:
    """만든 테이블을 지웁니다."""
    op.drop_table(_TABLE)
