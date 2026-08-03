"""Track one-time starter expert provisioning for new product users.

Revision ID: 20260803_0078
Revises: 20260802_0077
Create Date: 2026-08-03
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260803_0078"
down_revision = "20260802_0077"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing users keep their current Automation set. The temporary TRUE
    # default backfills those rows; changing the default to FALSE makes only
    # profiles created after this feature eligible for starter provisioning.
    op.add_column(
        "user_profiles",
        sa.Column(
            "starter_experts_initialized",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )
    op.alter_column(
        "user_profiles",
        "starter_experts_initialized",
        server_default=sa.false(),
    )


def downgrade() -> None:
    op.drop_column("user_profiles", "starter_experts_initialized")
