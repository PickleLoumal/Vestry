"""Add PostgreSQL text-search indexes used by global search.

Revision ID: 20260730_0076
Revises: 20260729_0075
Create Date: 2026-07-30
"""

from __future__ import annotations

from alembic import op

revision = "20260730_0076"
down_revision = "20260729_0075"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_goals_global_search "
        "ON goals USING gin (lower(title) gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_subscriptions_global_search "
        "ON subscriptions USING gin (lower(name) gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_accounts_global_search "
        "ON accounts USING gin (lower(name) gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_transactions_global_search "
        "ON transactions USING gin (lower(description) gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_installments_global_search "
        "ON installments USING gin (lower(name) gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_installments_global_search")
    op.execute("DROP INDEX IF EXISTS ix_transactions_global_search")
    op.execute("DROP INDEX IF EXISTS ix_accounts_global_search")
    op.execute("DROP INDEX IF EXISTS ix_subscriptions_global_search")
    op.execute("DROP INDEX IF EXISTS ix_goals_global_search")
