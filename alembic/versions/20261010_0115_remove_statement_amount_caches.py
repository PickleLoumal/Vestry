"""Keep statement identities and bank facts; remove derived monetary caches."""

import sqlalchemy as sa

from alembic import op

revision = "20261010_0115"
down_revision = "20261010_0114"
branch_labels = None
depends_on = None


def upgrade() -> None:
    table = "credit_card_statements"
    # The old previous_balance mixed a computed value with an issuer input.
    # Preserve the latter before dropping the derived column.
    op.add_column(table, sa.Column("confirmed_previous_balance", sa.Numeric(24, 4)))
    # ADD COLUMN holds the table lock until commit. Refuse to erase issuer
    # provenance if an older database has not populated the canonical input.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (
                SELECT 1 FROM credit_card_statements
                WHERE (is_confirmed OR source IN ('confirmed', 'reconciled'))
                  AND confirmed_balance IS NULL
            ) THEN
                RAISE EXCEPTION 'Bank-confirmed statements lack confirmed_balance; migration aborted';
            END IF;
        END $$
    """)
    op.execute("""
        UPDATE credit_card_statements
        SET confirmed_previous_balance = previous_balance
        WHERE confirmed_balance IS NOT NULL
    """)
    for name in (
        "ck_credit_card_statements_amounts_valid",
        "ck_credit_card_statements_payment_amounts_non_negative",
        "ck_credit_card_statements_status_valid",
    ):
        op.drop_constraint(name, table, type_="check")
    for name in (
        "previous_balance",
        "new_charges",
        "payments_credits",
        "statement_balance",
        "minimum_payment_due",
        "paid_amount",
        "cash_paid_amount",
        "statement_credit_amount",
        "balance_correction_amount",
        "status",
        "source",
        "is_confirmed",
    ):
        op.drop_column(table, name)
    op.create_check_constraint(
        "ck_credit_card_statements_confirmed_amounts_valid",
        table,
        "confirmed_minimum_payment_due IS NULL OR "
        "(confirmed_balance IS NOT NULL AND confirmed_minimum_payment_due >= 0 "
        "AND confirmed_minimum_payment_due <= greatest(confirmed_balance, 0))",
    )


def downgrade() -> None:
    raise RuntimeError(
        "Statement amount caches were removed; restore a database backup to run the old schema"
    )
