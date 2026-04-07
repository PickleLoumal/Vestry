"""Single linked account: do not include ledger balance unless user opts in.

Revision ID: 20260408_0018
Revises: 20260408_0017
Create Date: 2026-04-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260408_0018"
down_revision = "20260408_0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE piggy_bank_linked_accounts AS la
            SET include_ledger_balance = FALSE
            WHERE (
                SELECT COUNT(*)::int
                FROM piggy_bank_linked_accounts x
                WHERE x.piggy_bank_id = la.piggy_bank_id
            ) = 1
            """
        )
    )


def downgrade() -> None:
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
