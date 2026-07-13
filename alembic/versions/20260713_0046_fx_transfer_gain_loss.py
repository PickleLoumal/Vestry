"""Record reference-rate FX gain/loss for cross-currency settlements.

Revision ID: 20260713_0046
Revises: 20260713_0045
Create Date: 2026-07-13
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260713_0046"
down_revision = "20260713_0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "fx_execution_contexts",
        sa.Column("reference_rate", sa.Numeric(18, 10), nullable=True),
    )
    op.add_column(
        "fx_execution_contexts",
        sa.Column("reference_rate_source", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "fx_execution_contexts",
        sa.Column("gain_loss_amount", sa.Numeric(18, 6), nullable=True),
    )
    op.add_column(
        "fx_execution_contexts",
        sa.Column("gain_loss_currency", sa.String(length=3), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("fx_execution_contexts", "gain_loss_currency")
    op.drop_column("fx_execution_contexts", "gain_loss_amount")
    op.drop_column("fx_execution_contexts", "reference_rate_source")
    op.drop_column("fx_execution_contexts", "reference_rate")
