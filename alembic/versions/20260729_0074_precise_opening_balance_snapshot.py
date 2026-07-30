"""Add system-recorded time to opening balance snapshots.

Revision ID: 20260729_0074
Revises: 20260726_0073
Create Date: 2026-07-29
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260729_0074"
down_revision = "20260726_0073"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column(
            "opening_balance_recorded_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.execute(
        """
        UPDATE accounts
        SET opening_balance_recorded_at = created_at
        WHERE opening_balance_as_of IS NOT NULL
          AND opening_balance_recorded_at IS NULL
        """
    )


def downgrade() -> None:
    op.drop_column("accounts", "opening_balance_recorded_at")
