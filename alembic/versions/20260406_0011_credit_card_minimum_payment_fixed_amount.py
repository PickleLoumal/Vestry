"""Add fixed minimum payment amount to credit card profiles.

Revision ID: 20260406_0011
Revises: 20260406_0010
Create Date: 2026-04-06
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260406_0011"
down_revision = "20260406_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "credit_card_profiles",
        sa.Column("minimum_payment_fixed_amount", sa.Numeric(18, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("credit_card_profiles", "minimum_payment_fixed_amount")
