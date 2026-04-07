"""Mark income root categories as non-budgetable."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260407_0014"
down_revision = "20260407_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE categories SET is_budgetable = false WHERE type = 'income'"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE categories SET is_budgetable = true WHERE type = 'income'"
        )
    )
