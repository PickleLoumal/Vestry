"""Piggy banks: many-to-many links to funding accounts per goal.

Revision ID: 20260408_0016
Revises: 20260407_0015
Create Date: 2026-04-08
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260408_0016"
down_revision = "20260407_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "piggy_bank_linked_accounts",
        sa.Column("piggy_bank_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(
            ["piggy_bank_id"],
            ["piggy_banks.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("piggy_bank_id", "account_id"),
    )
    op.create_index(
        "ix_piggy_bank_linked_accounts_account_id",
        "piggy_bank_linked_accounts",
        ["account_id"],
        unique=False,
    )
    op.execute(
        sa.text(
            """
            INSERT INTO piggy_bank_linked_accounts
                (piggy_bank_id, account_id, sort_order)
            SELECT id, account_id, 0 FROM piggy_banks
            """
        )
    )
    op.drop_constraint("piggy_banks_account_id_fkey", "piggy_banks", type_="foreignkey")
    op.drop_column("piggy_banks", "account_id")


def downgrade() -> None:
    op.add_column(
        "piggy_banks",
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE piggy_banks AS pb
            SET account_id = x.account_id
            FROM (
                SELECT DISTINCT ON (piggy_bank_id)
                    piggy_bank_id,
                    account_id
                FROM piggy_bank_linked_accounts
                ORDER BY piggy_bank_id, sort_order, account_id
            ) AS x
            WHERE pb.id = x.piggy_bank_id
            """
        )
    )
    op.execute(sa.text("DELETE FROM piggy_banks WHERE account_id IS NULL"))
    op.alter_column("piggy_banks", "account_id", nullable=False)
    op.create_foreign_key(
        "piggy_banks_account_id_fkey",
        "piggy_banks",
        "accounts",
        ["account_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_index(
        "ix_piggy_bank_linked_accounts_account_id",
        table_name="piggy_bank_linked_accounts",
    )
    op.drop_table("piggy_bank_linked_accounts")
