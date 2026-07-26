"""Remove the inert credit-card grace period setting.

Revision ID: 20260726_0072
Revises: 20260726_0071
Create Date: 2026-07-26
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260726_0072"
down_revision = "20260726_0071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("credit_card_profiles", "grace_period_days")


def downgrade() -> None:
    op.add_column(
        "credit_card_profiles",
        sa.Column("grace_period_days", sa.Integer(), nullable=True),
    )
