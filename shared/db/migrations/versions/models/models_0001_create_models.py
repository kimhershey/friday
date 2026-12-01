"""
@file models_0001_create_models.py
@description 묶음 "모델"의 첫 변경 이력 — models, model_profiles, slots, deployments 테이블을 만듭니다.
@module shared.db.migrations.versions.models

Revision ID: models_0001
Revises:
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "models_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("models",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """models, model_profiles, slots, deployments 테이블을 만듭니다."""
    op.create_table(
        "models",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("version", sa.String(length=100), server_default="", nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("model_format", sa.String(length=32), nullable=False),
        sa.Column("quantization", sa.String(length=32), nullable=True),
        sa.Column("storage_key", sa.String(length=500), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=True),
        sa.Column("license_name", sa.String(length=200), nullable=True),
        sa.Column("license_commercial_use", sa.Boolean(), nullable=True),
        sa.Column("license_shareable", sa.Boolean(), nullable=True),
        sa.Column("origin_kind", sa.String(length=32), nullable=False),
        sa.Column("origin_ref", sa.Text(), nullable=False),
        sa.Column("base_model", sa.String(length=200), nullable=True),
        sa.Column("dataset_version", sa.String(length=100), nullable=True),
        sa.Column(
            "capabilities",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "measurements",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("status_detail", sa.Text(), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_models")),
        sa.UniqueConstraint("name", "version", name=op.f("uq_models_name")),
    )
    op.create_index("ix_models_status", "models", ["status"], unique=False)
    op.create_table(
        "deployments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("operating_mode", sa.String(length=16), nullable=False),
        sa.Column("slot_name", sa.String(length=32), nullable=False),
        sa.Column("model_id", sa.UUID(), nullable=True),
        sa.Column("previous_model_id", sa.UUID(), nullable=True),
        sa.Column(
            "budget", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["models.id"],
            name=op.f("fk_deployments_model_id_models"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["previous_model_id"],
            ["models.id"],
            name=op.f("fk_deployments_previous_model_id_models"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deployments")),
    )
    op.create_index("ix_deployments_created_at", "deployments", ["created_at"], unique=False)
    op.create_table(
        "model_profiles",
        sa.Column("model_id", sa.UUID(), nullable=False),
        sa.Column("profile_id", sa.String(length=100), nullable=False),
        sa.Column(
            "linked_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["models.id"],
            name=op.f("fk_model_profiles_model_id_models"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("model_id", name=op.f("pk_model_profiles")),
    )
    op.create_table(
        "slots",
        sa.Column("operating_mode", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("model_id", sa.UUID(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["model_id"], ["models.id"], name=op.f("fk_slots_model_id_models"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("operating_mode", "name", name=op.f("pk_slots")),
    )


def downgrade() -> None:
    """models, model_profiles, slots, deployments 테이블을 지웁니다."""
    op.drop_table("slots")
    op.drop_table("model_profiles")
    op.drop_index("ix_deployments_created_at", table_name="deployments")
    op.drop_table("deployments")
    op.drop_index("ix_models_status", table_name="models")
    op.drop_table("models")
