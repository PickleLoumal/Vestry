"""Add optional Lucide icon key on categories.

Revision ID: 20260408_0021
Revises: 20260408_0020
Create Date: 2026-04-08
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260408_0021"
down_revision = "20260408_0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "categories",
        sa.Column("icon_key", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("categories", "icon_key")
