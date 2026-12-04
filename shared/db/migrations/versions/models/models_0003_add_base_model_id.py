"""
@file models_0003_add_base_model_id.py
@description 묶음 "모델"의 세 번째 변경 이력 — 어댑터가 함께 올리는 바탕 모델(models.base_model_id)을 더합니다(TR-04).
@module shared.db.migrations.versions.models

Revision ID: models_0003
Revises: models_0002
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "models_0003"
down_revision: str | Sequence[str] | None = "models_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FOREIGN_KEY = "fk_models_base_model_id_models"
_INDEX = "ix_models_base_model_id"


def upgrade() -> None:
    """models에 바탕 모델의 번호를 더합니다. 어댑터가 있는 바탕 모델은 지우지 못합니다."""
    op.add_column("models", sa.Column("base_model_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        _FOREIGN_KEY, "models", "models", ["base_model_id"], ["id"], ondelete="RESTRICT"
    )
    op.create_index(_INDEX, "models", ["base_model_id"])


def downgrade() -> None:
    """바탕 모델의 번호를 없앱니다."""
    op.drop_index(_INDEX, table_name="models")
    op.drop_constraint(_FOREIGN_KEY, "models", type_="foreignkey")
    op.drop_column("models", "base_model_id")
