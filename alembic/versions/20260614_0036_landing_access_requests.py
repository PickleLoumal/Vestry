"""Add public landing-page access-request (waitlist) leads.

Revision ID: 20260614_0036
Revises: 20260606_0035
Create Date: 2026-06-14

A deliberately global, non-owner-scoped table. The public ``POST
/landing/access-requests`` endpoint inserts rows without an authenticated
principal, so RLS is intentionally *not* enabled here. Idempotency is
enforced by a unique constraint on the normalized email.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260614_0036"
down_revision = "20260606_0035"
branch_labels = None
depends_on = None


def _table_names(inspector: sa.Inspector) -> set[str]:
    return set(inspector.get_table_names())


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "landing_access_requests" in _table_names(inspector):
        return

    op.create_table(
        "landing_access_requests",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("email_normalized", sa.String(length=320), nullable=False),
        sa.Column(
            "source",
            sa.String(length=64),
            server_default="landing",
            nullable=False,
        ),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("referrer", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "email_normalized",
            name="uq_landing_access_requests_email_normalized",
        ),
    )
    op.create_index(
        "ix_landing_access_requests_created_at",
        "landing_access_requests",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "landing_access_requests" not in _table_names(inspector):
        return
    op.drop_index(
        "ix_landing_access_requests_created_at",
        table_name="landing_access_requests",
    )
    op.drop_table("landing_access_requests")
