"""Add short-transaction leases to the Automation event outbox.

Revision ID: 20260726_0069
Revises: 20260725_0068
Create Date: 2026-07-26
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260726_0069"
down_revision = "20260725_0068"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "automation_event_outbox",
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "automation_event_outbox",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_automation_event_outbox_lease_expires_at",
        "automation_event_outbox",
        ["lease_expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_automation_event_outbox_lease_expires_at",
        table_name="automation_event_outbox",
    )
    op.drop_column("automation_event_outbox", "lease_expires_at")
    op.drop_column("automation_event_outbox", "lease_owner")
