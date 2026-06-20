"""Add credit card statements and payment links.

Revision ID: 20260531_0034
Revises: 20260527_0033
Create Date: 2026-05-31
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260531_0034"
down_revision = "20260527_0033"
branch_labels = None
depends_on = None


def _enable_all_policy(table: str, predicate: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {table}_owner_all ON {table}")
    op.execute(
        f"""
        CREATE POLICY {table}_owner_all
        ON {table}
        FOR ALL
        USING ({predicate})
        WITH CHECK ({predicate})
        """
    )


def _add_default_funding_account_column() -> None:
    op.execute(
        """
        ALTER TABLE IF EXISTS credit_card_profiles
          ADD COLUMN IF NOT EXISTS default_funding_account_id uuid
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.credit_card_profiles') IS NOT NULL
               AND to_regclass('public.accounts') IS NOT NULL
               AND NOT EXISTS (
                   SELECT 1
                   FROM pg_constraint
                   WHERE conname = 'fk_credit_card_profiles_default_funding_account_id_accounts'
               )
            THEN
                EXECUTE '
                    ALTER TABLE credit_card_profiles
                      ADD CONSTRAINT fk_credit_card_profiles_default_funding_account_id_accounts
                      FOREIGN KEY (default_funding_account_id)
                      REFERENCES accounts(id)
                      ON DELETE SET NULL
                ';
            END IF;
        END $$;
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.credit_card_profiles') IS NOT NULL THEN
                EXECUTE '
                    CREATE INDEX IF NOT EXISTS ix_credit_card_profiles_default_funding_account_id
                    ON credit_card_profiles (default_funding_account_id)
                ';
            END IF;
        END $$;
        """
    )


def upgrade() -> None:
    _add_default_funding_account_column()

    op.create_table(
        "credit_card_statements",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cycle_start_date", sa.Date(), nullable=False),
        sa.Column("closing_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("previous_balance", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "new_charges",
            sa.Numeric(18, 2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "payments_credits",
            sa.Numeric(18, 2),
            server_default="0",
            nullable=False,
        ),
        sa.Column("statement_balance", sa.Numeric(18, 2), nullable=False),
        sa.Column("minimum_payment_due", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "paid_amount",
            sa.Numeric(18, 2),
            server_default="0",
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), server_default="closed", nullable=False),
        sa.Column("source", sa.String(length=32), server_default="derived", nullable=False),
        sa.Column(
            "is_confirmed",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "account_id",
            "closing_date",
            name="ux_credit_card_statements_account_closing_date",
        ),
    )
    op.create_index(
        "ix_credit_card_statements_account_id",
        "credit_card_statements",
        ["account_id"],
        unique=False,
    )
    op.create_index(
        "ix_credit_card_statements_ledger_id",
        "credit_card_statements",
        ["ledger_id"],
        unique=False,
    )
    op.create_index(
        "ix_credit_card_statements_closing_date",
        "credit_card_statements",
        ["closing_date"],
        unique=False,
    )
    op.create_index(
        "ix_credit_card_statements_due_date",
        "credit_card_statements",
        ["due_date"],
        unique=False,
    )

    op.create_table(
        "credit_card_statement_payments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("statement_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["statement_id"],
            ["credit_card_statements.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["transaction_id"], ["transactions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_credit_card_statement_payments_statement_id",
        "credit_card_statement_payments",
        ["statement_id"],
        unique=False,
    )
    op.create_index(
        "ix_credit_card_statement_payments_transaction_id",
        "credit_card_statement_payments",
        ["transaction_id"],
        unique=False,
    )

    _enable_all_policy(
        "credit_card_statements",
        "current_user_owns_ledger(ledger_id)",
    )
    _enable_all_policy(
        "credit_card_statement_payments",
        """
        EXISTS (
            SELECT 1
            FROM credit_card_statements s
            WHERE s.id = statement_id
              AND current_user_owns_ledger(s.ledger_id)
        )
        """,
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS credit_card_statement_payments_owner_all ON credit_card_statement_payments")
    op.execute("ALTER TABLE credit_card_statement_payments DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS credit_card_statements_owner_all ON credit_card_statements")
    op.execute("ALTER TABLE credit_card_statements DISABLE ROW LEVEL SECURITY")

    op.drop_index(
        "ix_credit_card_statement_payments_transaction_id",
        table_name="credit_card_statement_payments",
    )
    op.drop_index(
        "ix_credit_card_statement_payments_statement_id",
        table_name="credit_card_statement_payments",
    )
    op.drop_table("credit_card_statement_payments")

    op.drop_index("ix_credit_card_statements_due_date", table_name="credit_card_statements")
    op.drop_index(
        "ix_credit_card_statements_closing_date",
        table_name="credit_card_statements",
    )
    op.drop_index("ix_credit_card_statements_ledger_id", table_name="credit_card_statements")
    op.drop_index("ix_credit_card_statements_account_id", table_name="credit_card_statements")
    op.drop_table("credit_card_statements")

    op.execute("DROP INDEX IF EXISTS ix_credit_card_profiles_default_funding_account_id")
    op.execute(
        """
        ALTER TABLE IF EXISTS credit_card_profiles
          DROP CONSTRAINT IF EXISTS fk_credit_card_profiles_default_funding_account_id_accounts
        """
    )
    op.execute(
        """
        ALTER TABLE IF EXISTS credit_card_profiles
          DROP COLUMN IF EXISTS default_funding_account_id
        """
    )
