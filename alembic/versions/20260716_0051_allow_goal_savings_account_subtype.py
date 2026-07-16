"""Allow virtual Goal savings accounts under the hardened subtype constraint.

Revision ID: 20260716_0051
Revises: 20260716_0050
Create Date: 2026-07-16
"""

from __future__ import annotations

from alembic import op

revision = "20260716_0051"
down_revision = "20260716_0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0049 may already be applied in long-lived environments, so editing that
    # historical revision alone cannot make the new virtual-account subtype
    # writable there. Rebuild the constraint in a forward-only revision.
    op.drop_constraint(
        "ck_accounts_subtype_matches_type",
        "accounts",
        type_="check",
    )
    op.create_check_constraint(
        "ck_accounts_subtype_matches_type",
        "accounts",
        "subtype IS NULL OR "
        "(type = 'asset' AND subtype IN "
        "('checking', 'savings', 'cash', 'e_wallet', 'goal_savings')) OR "
        "(type = 'liability' AND subtype IN "
        "('credit_card', 'loan', 'line_of_credit'))",
    )


def downgrade() -> None:
    raise RuntimeError(
        "Virtual Goal accounts may already use subtype goal_savings; restore a "
        "pre-migration backup instead of removing the allowed subtype"
    )
