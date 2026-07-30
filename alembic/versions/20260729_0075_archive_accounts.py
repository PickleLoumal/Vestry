"""Add reversible account archival.

Revision ID: 20260729_0075
Revises: 20260729_0074
Create Date: 2026-07-29
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260729_0075"
down_revision = "20260729_0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_accounts_archived_at",
        "accounts",
        ["archived_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_accounts_archived_at", table_name="accounts")
    op.drop_column("accounts", "archived_at")
