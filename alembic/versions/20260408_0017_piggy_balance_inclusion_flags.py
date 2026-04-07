"""Per linked account: optional ledger balance inclusion for savings progress.

Revision ID: 20260408_0017
Revises: 20260408_0016
Create Date: 2026-04-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260408_0017"
down_revision = "20260408_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "piggy_bank_linked_accounts",
        sa.Column(
            "include_ledger_balance",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.execute(
        sa.text(
            """
            UPDATE piggy_bank_linked_accounts AS la
            SET include_ledger_balance = TRUE
            WHERE (
                SELECT COUNT(*)::int
                FROM piggy_bank_linked_accounts x
                WHERE x.piggy_bank_id = la.piggy_bank_id
            ) = 1
            """
        )
    )
    op.alter_column(
        "piggy_bank_linked_accounts",
        "include_ledger_balance",
        server_default=None,
    )


def downgrade() -> None:
    op.drop_column("piggy_bank_linked_accounts", "include_ledger_balance")
