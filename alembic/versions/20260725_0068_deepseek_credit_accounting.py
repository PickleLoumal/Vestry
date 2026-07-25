"""Extend platform-funded Vestry Credit accounting to DeepSeek.

Revision ID: 20260725_0068
Revises: 20260723_0067
Create Date: 2026-07-25
"""

from __future__ import annotations

from alembic import op

revision = "20260725_0068"
down_revision = "20260723_0067"
branch_labels = None
depends_on = None

_PROVIDER_CONSTRAINTS = (
    ("provider_usage_attempts", "ck_provider_attempt_provider"),
    ("credit_cost_receipts", "ck_credit_receipt_provider"),
    ("provider_billing_statements", "ck_provider_statement_provider"),
)


def upgrade() -> None:
    for table, constraint in _PROVIDER_CONSTRAINTS:
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(
            constraint,
            table,
            "provider IN ('deepseek', 'glm', 'voyage')",
        )


def downgrade() -> None:
    # Existing DeepSeek accounting facts intentionally make this downgrade
    # fail instead of silently deleting immutable provider-cost records.
    for table, constraint in reversed(_PROVIDER_CONSTRAINTS):
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(
            constraint,
            table,
            "provider IN ('glm', 'voyage')",
        )
