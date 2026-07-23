"""Restrict provider billing statements to the admin database role.

Revision ID: 20260723_0066
Revises: 20260723_0065
Create Date: 2026-07-23
"""

from __future__ import annotations

from alembic import op

revision = "20260723_0066"
down_revision = "20260723_0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # No user policy is intentional. Admin endpoints use the trusted backend
    # database role; ordinary RLS-bound application roles cannot read/write
    # provider-account invoices.
    op.execute("ALTER TABLE provider_billing_statements ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("ALTER TABLE provider_billing_statements DISABLE ROW LEVEL SECURITY")
