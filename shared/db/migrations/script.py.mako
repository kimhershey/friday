"""
@file ${up_revision}_${rev_id}.py
@description ${message}
@module shared.db.migrations.versions

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
${imports if imports else ""}

revision: str = ${repr(up_revision)}
down_revision: str | Sequence[str] | None = ${repr(down_revision)}
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    """변경을 적용합니다."""
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    """변경을 되돌립니다."""
    ${downgrades if downgrades else "pass"}
