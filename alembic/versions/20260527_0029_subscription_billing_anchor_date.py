"""Replace subscription next billing date with billing anchor date.

Revision ID: 20260527_0029
Revises: 20260514_0028
Create Date: 2026-05-27
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260527_0029"
down_revision = "20260514_0028"
branch_labels = None
depends_on = None


def _column_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = _column_names(inspector, "subscriptions")

    if "billing_anchor_date" not in columns:
        op.add_column(
            "subscriptions",
            sa.Column("billing_anchor_date", sa.Date(), nullable=True),
        )
        if "next_billing_date" in columns:
            op.execute(
                "UPDATE subscriptions SET billing_anchor_date = next_billing_date"
            )
        op.alter_column("subscriptions", "billing_anchor_date", nullable=False)

    columns = _column_names(sa.inspect(bind), "subscriptions")
    if "next_billing_date" in columns:
        op.drop_column("subscriptions", "next_billing_date")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = _column_names(inspector, "subscriptions")

    if "next_billing_date" not in columns:
        op.add_column(
            "subscriptions",
            sa.Column("next_billing_date", sa.Date(), nullable=True),
        )
        if "billing_anchor_date" in columns:
            op.execute(
                "UPDATE subscriptions SET next_billing_date = billing_anchor_date"
            )
        op.alter_column("subscriptions", "next_billing_date", nullable=False)

    columns = _column_names(sa.inspect(bind), "subscriptions")
    if "billing_anchor_date" in columns:
        op.drop_column("subscriptions", "billing_anchor_date")
