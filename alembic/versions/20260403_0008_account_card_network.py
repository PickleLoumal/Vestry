"""Add card_network for payment card visuals on accounts.

Revision ID: 20260403_0008
Revises: 20260402_0007
Create Date: 2026-04-03
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260403_0008"
down_revision = "20260402_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column(
            "card_network",
            sa.String(length=16),
            nullable=False,
            server_default="generic",
        ),
    )
    # Backfill known HSBC-style labels (Simplified + Traditional where applicable).
    op.execute(
        """
        UPDATE accounts SET card_network = 'mastercard'
        WHERE name LIKE '%汇丰One%' OR name LIKE '%滙豐One%'
        """
    )
    op.execute(
        """
        UPDATE accounts SET card_network = 'visa'
        WHERE name LIKE '%汇财金卡%' OR name LIKE '%匯財金卡%'
        """
    )


def downgrade() -> None:
    op.drop_column("accounts", "card_network")
