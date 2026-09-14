"""Persist account liquidity without inferring it from names or account types."""

import sqlalchemy as sa

from alembic import op

revision = "20260914_0099"
down_revision = "20260913_0098"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("is_liquid", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("accounts", "is_liquid")
