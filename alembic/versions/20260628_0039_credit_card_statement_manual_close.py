"""Add manual close override for credit card statements.

Revision ID: 20260628_0039
Revises: 20260614_0038
Create Date: 2026-06-28
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260628_0039"
down_revision = "20260614_0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "credit_card_statements",
        sa.Column("manual_close_date", sa.Date(), nullable=True),
    )
    op.add_column(
        "credit_card_statements",
        sa.Column("manual_close_note", sa.Text(), nullable=True),
    )
    op.add_column(
        "credit_card_statements",
        sa.Column("manual_close_updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("credit_card_statements", "manual_close_updated_at")
    op.drop_column("credit_card_statements", "manual_close_note")
    op.drop_column("credit_card_statements", "manual_close_date")
