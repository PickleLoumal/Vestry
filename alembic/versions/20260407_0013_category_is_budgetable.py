"""Add is_budgetable to categories.

Revision ID: 20260407_0013
Revises: 20260406_0012
Create Date: 2026-04-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260407_0013"
down_revision = "20260406_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "categories",
        sa.Column(
            "is_budgetable",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )


def downgrade() -> None:
    op.drop_column("categories", "is_budgetable")
