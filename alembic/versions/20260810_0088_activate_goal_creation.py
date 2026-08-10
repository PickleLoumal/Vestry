"""Create Goals active and retire persisted drafts.

Revision ID: 20260810_0088
Revises: 20260810_0087
Create Date: 2026-08-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260810_0088"
down_revision: str | None = "20260810_0087"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "goals",
        "lifecycle_state",
        existing_type=sa.String(length=32),
        server_default="active",
        existing_nullable=False,
    )
    op.execute(
        "UPDATE goals SET lifecycle_state = 'active' WHERE lifecycle_state = 'draft'"
    )


def downgrade() -> None:
    op.alter_column(
        "goals",
        "lifecycle_state",
        existing_type=sa.String(length=32),
        server_default="draft",
        existing_nullable=False,
    )
