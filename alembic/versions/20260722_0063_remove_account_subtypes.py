"""Remove account subtypes and promote credit card to a primary account type.

Revision ID: 20260722_0063
Revises: 20260721_0062
Create Date: 2026-07-22
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260722_0063"
down_revision = "20260721_0062"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_accounts_subtype_matches_type", "accounts", type_="check")
    op.drop_constraint("ck_accounts_type_valid", "accounts", type_="check")
    op.execute(
        sa.text(
            "UPDATE accounts AS account SET type = 'credit_card' "
            "WHERE subtype = 'credit_card' OR EXISTS ("
            "SELECT 1 FROM credit_card_profiles AS profile "
            "WHERE profile.account_id = account.id)"
        )
    )
    op.create_check_constraint(
        "ck_accounts_type_valid",
        "accounts",
        "type IN ('asset', 'liability', 'credit_card')",
    )
    op.drop_index("ix_accounts_subtype", table_name="accounts")
    op.drop_column("accounts", "subtype")


def downgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column("subtype", sa.String(length=32), nullable=True),
    )
    op.create_index("ix_accounts_subtype", "accounts", ["subtype"], unique=False)
    op.execute(
        sa.text(
            "UPDATE accounts SET subtype = 'credit_card', type = 'liability' "
            "WHERE type = 'credit_card'"
        )
    )
    op.drop_constraint("ck_accounts_type_valid", "accounts", type_="check")
    op.create_check_constraint(
        "ck_accounts_type_valid",
        "accounts",
        "type IN ('asset', 'liability')",
    )
    op.create_check_constraint(
        "ck_accounts_subtype_matches_type",
        "accounts",
        "subtype IS NULL OR "
        "(type = 'asset' AND subtype IN "
        "('checking', 'savings', 'cash', 'e_wallet', 'goal_savings')) OR "
        "(type = 'liability' AND subtype IN "
        "('credit_card', 'loan', 'line_of_credit'))",
    )
