"""Each asset account may link to at most one savings goal.

Revision ID: 20260408_0019
Revises: 20260408_0018
Create Date: 2026-04-08
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260408_0019"
down_revision = "20260408_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Dedupe links: one row per account (earliest goal by created_at, then id).
    op.execute(
        sa.text(
            """
            DELETE FROM piggy_bank_linked_accounts AS pbla
            USING (
                SELECT piggy_bank_id, account_id
                FROM (
                    SELECT
                        pbla_inner.piggy_bank_id,
                        pbla_inner.account_id,
                        ROW_NUMBER() OVER (
                            PARTITION BY pbla_inner.account_id
                            ORDER BY pb.created_at ASC NULLS LAST,
                                pbla_inner.piggy_bank_id ASC
                        ) AS rn
                    FROM piggy_bank_linked_accounts AS pbla_inner
                    JOIN piggy_banks AS pb ON pb.id = pbla_inner.piggy_bank_id
                ) AS ranked
                WHERE rn > 1
            ) AS losers
            WHERE pbla.piggy_bank_id = losers.piggy_bank_id
              AND pbla.account_id = losers.account_id
            """
        )
    )
    # Remove goals that have no linked accounts after dedupe (CASCADE events).
    op.execute(
        sa.text(
            """
            DELETE FROM piggy_banks AS pb
            WHERE NOT EXISTS (
                SELECT 1
                FROM piggy_bank_linked_accounts AS l
                WHERE l.piggy_bank_id = pb.id
            )
            """
        )
    )
    op.drop_index(
        "ix_piggy_bank_linked_accounts_account_id",
        table_name="piggy_bank_linked_accounts",
    )
    op.create_unique_constraint(
        "uq_piggy_bank_linked_accounts_account_id",
        "piggy_bank_linked_accounts",
        ["account_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_piggy_bank_linked_accounts_account_id",
        "piggy_bank_linked_accounts",
        type_="unique",
    )
    op.create_index(
        "ix_piggy_bank_linked_accounts_account_id",
        "piggy_bank_linked_accounts",
        ["account_id"],
        unique=False,
    )
