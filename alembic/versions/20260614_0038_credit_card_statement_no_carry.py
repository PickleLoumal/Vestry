"""Add credit card statement no-carry override.

Revision ID: 20260614_0038
Revises: 20260614_0037
Create Date: 2026-06-14
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260614_0038"
down_revision = "20260614_0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "credit_card_statements",
        sa.Column(
            "carry_forward_disabled",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
    )
    op.add_column(
        "credit_card_statements",
        sa.Column("carry_forward_note", sa.Text(), nullable=True),
    )
    op.add_column(
        "credit_card_statements",
        sa.Column("carry_forward_updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("credit_card_statements", "carry_forward_updated_at")
    op.drop_column("credit_card_statements", "carry_forward_note")
    op.drop_column("credit_card_statements", "carry_forward_disabled")
