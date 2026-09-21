"""Add explicit asset liquidity and liability debt classifications.

Revision ID: 20260920_0103
Revises: 20260916_0102
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260920_0103"
down_revision = "20260916_0102"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column("liquidity_class", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "accounts",
        sa.Column("debt_class", sa.String(length=32), nullable=True),
    )
    op.execute(
        "UPDATE accounts SET liquidity_class = 'unclassified' WHERE type = 'asset'"
    )
    op.execute(
        "UPDATE accounts SET debt_class = 'unclassified' WHERE type = 'liability'"
    )
    op.execute("SET CONSTRAINTS accounts_journal_shape_gate IMMEDIATE")
    op.create_check_constraint(
        "ck_accounts_financial_classification",
        "accounts",
        """
        (
            type = 'asset'
            AND liquidity_class IN (
                'cash', 'marketable', 'restricted', 'illiquid', 'unclassified'
            )
            AND debt_class IS NULL
        ) OR (
            type = 'liability'
            AND liquidity_class IS NULL
            AND debt_class IN ('mortgage', 'other', 'unclassified')
        ) OR (
            type = 'credit_card'
            AND liquidity_class IS NULL
            AND debt_class IS NULL
        )
        """,
    )
    op.drop_column("accounts", "is_liquid")
    op.execute("SET CONSTRAINTS accounts_journal_shape_gate DEFERRED")
    op.execute("DELETE FROM goal_assessment_snapshots")


def downgrade() -> None:
    op.add_column("accounts", sa.Column("is_liquid", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.drop_constraint(
        "ck_accounts_financial_classification",
        "accounts",
        type_="check",
    )
    op.drop_column("accounts", "debt_class")
    op.drop_column("accounts", "liquidity_class")
