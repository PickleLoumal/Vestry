"""Harden Credit conversion and provider statement arithmetic.

Revision ID: 20260723_0065
Revises: 20260723_0064
Create Date: 2026-07-23
"""

from __future__ import annotations

from alembic import op

revision = "20260723_0065"
down_revision = "20260723_0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_credit_receipt_credit_conversion",
        "credit_cost_receipts",
        "credit_microcredits = (cost_usd_ticks + 12) / 25",
    )
    op.create_check_constraint(
        "ck_provider_statement_net",
        "provider_billing_statements",
        "ABS((gross_cost_usd_ticks - provider_credit_usd_ticks) "
        "- net_cost_usd_ticks) <= 1000000",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_provider_statement_net",
        "provider_billing_statements",
        type_="check",
    )
    op.drop_constraint(
        "ck_credit_receipt_credit_conversion",
        "credit_cost_receipts",
        type_="check",
    )
