"""Allow the overdue status emitted by credit-card statement materialization.

Revision ID: 20260716_0052
Revises: 20260716_0051
Create Date: 2026-07-16
"""

from __future__ import annotations

from sqlalchemy import text

from alembic import op

revision = "20260716_0052"
down_revision = "20260716_0051"
branch_labels = None
depends_on = None

_CONSTRAINT_NAME = "ck_credit_card_statements_status_valid"
_STATUSES = "('open', 'closed', 'unpaid', 'partially_paid', 'paid', 'overdue')"
_LEGACY_STATUSES = "('open', 'closed', 'unpaid', 'partially_paid', 'paid')"


def upgrade() -> None:
    # The repository has always derived ``overdue`` after the due date. Keep the
    # persisted contract in lockstep so listing/materializing a delinquent card
    # cannot fail at flush time.
    op.drop_constraint(
        _CONSTRAINT_NAME,
        "credit_card_statements",
        type_="check",
    )
    op.create_check_constraint(
        _CONSTRAINT_NAME,
        "credit_card_statements",
        f"status IN {_STATUSES}",
    )


def downgrade() -> None:
    overdue_count = op.get_bind().execute(
        text(
            "SELECT count(*) FROM credit_card_statements "
            "WHERE status = 'overdue'"
        )
    ).scalar_one()
    if overdue_count:
        raise RuntimeError(
            "Cannot remove the overdue status while overdue statements exist; "
            "restore a pre-migration backup instead"
        )
    op.drop_constraint(
        _CONSTRAINT_NAME,
        "credit_card_statements",
        type_="check",
    )
    op.create_check_constraint(
        _CONSTRAINT_NAME,
        "credit_card_statements",
        f"status IN {_LEGACY_STATUSES}",
    )
