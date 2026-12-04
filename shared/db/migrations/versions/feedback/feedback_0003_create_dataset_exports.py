"""
@file feedback_0003_create_dataset_exports.py
@description 묶음 "피드백과 학습 데이터"의 세 번째 변경 이력 — 학습 데이터 묶음의 목록(dataset_exports, dataset_export_items)을 만듭니다.
@module shared.db.migrations.versions.feedback

Revision ID: feedback_0003
Revises: feedback_0002
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "feedback_0003"
down_revision: str | Sequence[str] | None = "feedback_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """dataset_exports와 dataset_export_items 테이블을 만듭니다."""
    op.create_table(
        "dataset_exports",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("job_id", sa.UUID(), nullable=True),
        sa.Column(
            "criteria",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("sample_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("mask_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "mask_counts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "files",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("checksum", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_exports")),
        sa.UniqueConstraint("version", name=op.f("uq_dataset_exports_version")),
    )
    op.create_table(
        "dataset_export_items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("export_id", sa.UUID(), nullable=False),
        sa.Column("sample_id", sa.UUID(), nullable=False),
        sa.Column("message_id", sa.UUID(), nullable=False),
        sa.Column("pair_hash", sa.String(length=64), nullable=False),
        sa.Column("mask_count", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(
            ["export_id"],
            ["dataset_exports.id"],
            name=op.f("fk_dataset_export_items_export_id_dataset_exports"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_export_items")),
    )
    op.create_index(
        "ix_dataset_export_items_export_id", "dataset_export_items", ["export_id"], unique=False
    )


def downgrade() -> None:
    """dataset_export_items와 dataset_exports 테이블을 지웁니다."""
    op.drop_index("ix_dataset_export_items_export_id", table_name="dataset_export_items")
    op.drop_table("dataset_export_items")
    op.drop_table("dataset_exports")
