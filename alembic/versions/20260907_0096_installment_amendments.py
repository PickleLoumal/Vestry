"""Preserve installment schedules across prospective amendments."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260907_0096"
down_revision = "20260903_0095"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "installments",
        sa.Column("edit_revision", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "installments",
        sa.Column("schedule_snapshot", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    # An amended schedule cannot safely be flattened into uniform historic terms.
    raise RuntimeError(
        "Installment amendments require preserving schedule_snapshot; downgrade is not supported"
    )
