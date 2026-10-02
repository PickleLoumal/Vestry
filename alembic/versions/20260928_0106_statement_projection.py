"""Separate confirmed amounts and targeted corrections from derived snapshots."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260928_0106"
down_revision = "20260925_0105"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "credit_card_statements", sa.Column("confirmed_balance", sa.Numeric(24, 4))
    )
    op.add_column(
        "credit_card_statements",
        sa.Column("confirmed_minimum_payment_due", sa.Numeric(24, 4)),
    )
    op.add_column(
        "account_reconciliations",
        sa.Column("statement_id", postgresql.UUID(as_uuid=True)),
    )
    op.create_foreign_key(
        "fk_reconciliation_statement",
        "account_reconciliations",
        "credit_card_statements",
        ["statement_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_account_reconciliations_statement_id",
        "account_reconciliations",
        ["statement_id"],
    )
    # Recover the durable relation once. Runtime never parses descriptive text
    # or historical idempotency-key formats to decide financial ownership.
    op.execute("""
        UPDATE account_reconciliations AS r SET statement_id = s.id
        FROM credit_card_statements AS s
        JOIN credit_card_statement_payments AS p ON p.statement_id = s.id
        WHERE r.account_id = s.account_id AND r.ledger_id = s.ledger_id
          AND r.trigger_source = 'credit_card_statement_payment'
          AND r.idempotency_key = 'credit-card-statement:' || s.id::text || ':payment:' || p.transaction_id::text
    """)
    # Preserve the explicit historical amount; refreshing a projection must not
    # invent a replacement for an imported or previously confirmed statement.
    # Newly reconciled derived cycles no longer become confirmed snapshots.
    op.execute("""
        UPDATE credit_card_statements
        SET confirmed_balance = statement_balance + balance_correction_amount,
            confirmed_minimum_payment_due = minimum_payment_due,
            source = 'confirmed', is_confirmed = true
        WHERE is_confirmed OR source IN ('confirmed', 'reconciled')
    """)


def downgrade() -> None:
    op.drop_index(
        "ix_account_reconciliations_statement_id", table_name="account_reconciliations"
    )
    op.drop_constraint(
        "fk_reconciliation_statement", "account_reconciliations", type_="foreignkey"
    )
    op.drop_column("account_reconciliations", "statement_id")
    op.drop_column("credit_card_statements", "confirmed_balance")
    op.drop_column("credit_card_statements", "confirmed_minimum_payment_due")
