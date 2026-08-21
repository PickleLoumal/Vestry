"""Persist canonical payment and reconciliation action identities.

Revision ID: 20260821_0092
Revises: 20260814_0091
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260821_0092"
down_revision = "20260814_0091"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "credit_card_statement_payments",
        sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "credit_card_statement_payments",
        sa.Column("request_payload", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "account_reconciliations",
        sa.Column("request_kind", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "account_reconciliations",
        sa.Column("transaction_date", sa.Date(), nullable=True),
    )
    op.add_column(
        "account_reconciliations",
        sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "account_reconciliations",
        sa.Column("request_payload", postgresql.JSONB(), nullable=True),
    )

    op.execute(
        "UPDATE credit_card_statement_payments "
        "SET request_payload = '{\"contract_version\":\"historical\"}'::jsonb, "
        "request_fingerprint = "
        "'b62e2846b03fd5dc0808d2c7af39d9dc96a59c46a6190a5972a1a5a58a2f4ad7'"
    )
    op.execute(
        "UPDATE account_reconciliations "
        "SET request_kind = 'target_balance', "
        "transaction_date = COALESCE("
        "  (SELECT ct.date FROM current_transactions ct "
        "   WHERE ct.id = account_reconciliations.correction_transaction_id), "
        "  created_at::date"
        "), request_payload = "
        "'{\"contract_version\":\"historical\","
        "\"request_kind\":\"target_balance\"}'::jsonb, "
        "request_fingerprint = "
        "'17884528147d4a29d5f3571cc84e23d3c1526a5b9ab2397fea75e98cc8c76b80'"
    )
    for table, columns in (
        (
            "credit_card_statement_payments",
            ("request_fingerprint", "request_payload"),
        ),
        (
            "account_reconciliations",
            (
                "request_kind",
                "transaction_date",
                "request_fingerprint",
                "request_payload",
            ),
        ),
    ):
        for column in columns:
            op.alter_column(table, column, nullable=False)


def downgrade() -> None:
    for column in (
        "request_payload",
        "request_fingerprint",
        "transaction_date",
        "request_kind",
    ):
        op.drop_column("account_reconciliations", column)
    for column in ("request_payload", "request_fingerprint"):
        op.drop_column("credit_card_statement_payments", column)
