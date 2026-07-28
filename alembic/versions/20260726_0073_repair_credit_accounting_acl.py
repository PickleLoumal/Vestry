"""Repair Credit accounting ACLs lost by desktop backup restore.

Revision ID: 20260726_0073
Revises: 20260726_0072
Create Date: 2026-07-26
"""

from __future__ import annotations

from alembic import op

revision = "20260726_0073"
down_revision = "20260726_0072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        REVOKE ALL ON
            ai_usage_events,
            credit_cost_receipts,
            provider_usage_attempts,
            provider_billing_statements,
            provider_billing_statement_lines
        FROM PUBLIC
        """
    )
    op.execute(
        """
        GRANT SELECT, INSERT, UPDATE ON ai_usage_events
        TO vestry_credit_runtime
        """
    )
    op.execute(
        """
        GRANT SELECT, INSERT ON credit_cost_receipts
        TO vestry_credit_runtime
        """
    )
    op.execute(
        """
        GRANT SELECT, INSERT, UPDATE ON provider_usage_attempts
        TO vestry_credit_runtime
        """
    )
    op.execute(
        """
        GRANT SELECT ON
            ai_usage_events,
            credit_cost_receipts,
            provider_usage_attempts
        TO vestry_credit_admin
        """
    )
    op.execute(
        """
        GRANT SELECT, INSERT, UPDATE ON
            provider_billing_statements,
            provider_billing_statement_lines
        TO vestry_credit_admin
        """
    )
    op.execute(
        """
        GRANT EXECUTE ON FUNCTION current_app_user_id()
        TO vestry_credit_runtime, vestry_credit_admin
        """
    )


def downgrade() -> None:
    # These grants belong to the Credit accounting boundary introduced in
    # 0067. Downgrading this repair must not break that older contract.
    pass
