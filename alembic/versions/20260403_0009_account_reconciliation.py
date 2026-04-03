"""Account reconciliation headers, system account metadata.

Revision ID: 20260403_0009
Revises: 20260403_0008
Create Date: 2026-04-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260403_0009"
down_revision = "20260403_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column(
            "is_system",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "accounts",
        sa.Column("system_purpose", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "accounts",
        sa.Column("linked_account_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_accounts_linked_account_id",
        "accounts",
        "accounts",
        ["linked_account_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_accounts_linked_account_id",
        "accounts",
        ["linked_account_id"],
        unique=False,
    )

    op.create_table(
        "account_reconciliations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("balance_before", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("target_balance", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("difference_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("balance_after", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("correction_transaction_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="posted",
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "trigger_source",
            sa.String(length=64),
            nullable=False,
            server_default="account_detail_inline_edit",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["correction_transaction_id"], ["transactions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_account_reconciliations_ledger_id",
        "account_reconciliations",
        ["ledger_id"],
        unique=False,
    )
    op.create_index(
        "ix_account_reconciliations_account_id",
        "account_reconciliations",
        ["account_id"],
        unique=False,
    )
    op.create_index(
        "ix_account_reconciliations_correction_transaction_id",
        "account_reconciliations",
        ["correction_transaction_id"],
        unique=False,
    )
    op.create_index(
        "ux_account_reconciliations_ledger_idempotency",
        "account_reconciliations",
        ["ledger_id", "idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ux_account_reconciliations_ledger_idempotency",
        table_name="account_reconciliations",
    )
    op.drop_index(
        "ix_account_reconciliations_correction_transaction_id",
        table_name="account_reconciliations",
    )
    op.drop_index("ix_account_reconciliations_account_id", table_name="account_reconciliations")
    op.drop_index("ix_account_reconciliations_ledger_id", table_name="account_reconciliations")
    op.drop_table("account_reconciliations")

    op.drop_index("ix_accounts_linked_account_id", table_name="accounts")
    op.drop_constraint("fk_accounts_linked_account_id", "accounts", type_="foreignkey")
    op.drop_column("accounts", "linked_account_id")
    op.drop_column("accounts", "system_purpose")
    op.drop_column("accounts", "is_system")
