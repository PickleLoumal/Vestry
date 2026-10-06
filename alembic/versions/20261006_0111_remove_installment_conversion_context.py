"""Remove the remaining installment source metadata."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261006_0111"
down_revision = "20261006_0110"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("installments", "conversion_context")


def downgrade() -> None:
    # Deleted source notes cannot be reconstructed; accounting columns remain.
    op.add_column(
        "installments",
        sa.Column("conversion_context", postgresql.JSONB(), nullable=True),
    )
