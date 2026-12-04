"""
@file models_0002_create_eval_runs.py
@description 묶음 "모델"의 두 번째 변경 이력 — 모델 평가의 결과(eval_runs)를 만듭니다(TR-04).
@module shared.db.migrations.versions.models

Revision ID: models_0002
Revises: models_0001
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "models_0002"
down_revision: str | Sequence[str] | None = "models_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """eval_runs 테이블을 만듭니다."""
    op.create_table(
        "eval_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("model_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("job_id", sa.UUID(), nullable=True),
        sa.Column("profile_id", sa.String(length=100), nullable=True),
        sa.Column("spec_label", sa.String(length=100), nullable=True),
        sa.Column("dataset_version", sa.String(length=100), nullable=True),
        sa.Column(
            "sets",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("total", sa.Integer(), server_default="0", nullable=False),
        sa.Column("passed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["models.id"],
            name=op.f("fk_eval_runs_model_id_models"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_eval_runs")),
    )
    op.create_index(
        "ix_eval_runs_model_id_created_at", "eval_runs", ["model_id", "created_at"], unique=False
    )


def downgrade() -> None:
    """eval_runs 테이블을 지웁니다."""
    op.drop_index("ix_eval_runs_model_id_created_at", table_name="eval_runs")
    op.drop_table("eval_runs")
