"""Replace the global card grace-period rule with chronological ordering.

Revision ID: 20260716_0053
Revises: 20260716_0052
Create Date: 2026-07-16
"""

from __future__ import annotations

from alembic import op

revision = "20260716_0053"
down_revision = "20260716_0052"
branch_labels = None
depends_on = None

_TABLE = "credit_card_statements"
_MINIMUM_GRACE_CONSTRAINT = (
    "ck_credit_card_statements_minimum_grace_period"
)
_DUE_AFTER_CLOSE_CONSTRAINT = "ck_credit_card_statements_due_after_close"


def _drop_check_if_exists(name: str) -> None:
    op.execute(f'ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS "{name}"')


def _add_not_valid_check(name: str, expression: str) -> None:
    op.execute(
        f'ALTER TABLE {_TABLE} ADD CONSTRAINT "{name}" '
        f"CHECK ({expression}) NOT VALID"
    )


def upgrade() -> None:
    # Grace periods are jurisdiction- and issuer-specific. The database only
    # owns the universal accounting invariant: a due date follows its close.
    _drop_check_if_exists(_MINIMUM_GRACE_CONSTRAINT)
    _add_not_valid_check(
        _DUE_AFTER_CLOSE_CONSTRAINT,
        "due_date > closing_date",
    )


def downgrade() -> None:
    _drop_check_if_exists(_DUE_AFTER_CLOSE_CONSTRAINT)
    # NOT VALID intentionally restores the legacy write rule without scanning
    # short-grace statements created while this revision was active. PostgreSQL
    # will still enforce the restored 21-day rule for subsequent writes.
    _add_not_valid_check(
        _MINIMUM_GRACE_CONSTRAINT,
        "due_date >= closing_date + 21",
    )
