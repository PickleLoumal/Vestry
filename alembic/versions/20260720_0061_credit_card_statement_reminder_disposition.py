"""Add explicit credit-card statement reminder disposition.

Revision ID: 20260720_0061
Revises: 20260719_0060
Create Date: 2026-07-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260720_0061"
down_revision: str | None = "20260719_0060"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "credit_card_statements"
_CHECK = "ck_credit_card_statements_reminder_disposition_valid"


def upgrade() -> None:
    op.add_column(
        _TABLE,
        sa.Column(
            "reminder_disposition",
            sa.String(length=32),
            nullable=False,
            server_default="active",
        ),
    )
    op.add_column(
        _TABLE,
        sa.Column("reminder_suppression_reason", sa.String(length=64), nullable=True),
    )
    op.add_column(
        _TABLE,
        sa.Column(
            "reminder_disposition_updated_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        _TABLE,
        sa.Column("reminder_suppressed_by_actor", sa.String(length=64), nullable=True),
    )
    op.create_check_constraint(
        _CHECK,
        _TABLE,
        "reminder_disposition IN ('active', 'user_suppressed')",
    )

    # Existing manual-close and no-carry choices were explicit user actions.
    # Backfill them as reminder suppression without redefining natural close.
    op.execute(
        f"""
        UPDATE {_TABLE} AS statement
        SET reminder_disposition = 'user_suppressed',
            reminder_suppression_reason = CASE
                WHEN statement.carry_forward_disabled
                     AND statement.manual_close_date IS NOT NULL
                    THEN 'carry_forward_disabled+manual_close'
                WHEN statement.carry_forward_disabled
                    THEN 'carry_forward_disabled'
                ELSE 'manual_close'
            END,
            reminder_disposition_updated_at = COALESCE(
                GREATEST(
                    statement.carry_forward_updated_at,
                    statement.manual_close_updated_at
                ),
                statement.updated_at
            ),
            reminder_suppressed_by_actor = ledger.owner_user_id
        FROM ledgers AS ledger
        WHERE statement.ledger_id = ledger.id
          AND (
              statement.carry_forward_disabled
              OR statement.manual_close_date IS NOT NULL
          )
        """
    )


def downgrade() -> None:
    op.drop_constraint(_CHECK, _TABLE, type_="check")
    op.drop_column(_TABLE, "reminder_suppressed_by_actor")
    op.drop_column(_TABLE, "reminder_disposition_updated_at")
    op.drop_column(_TABLE, "reminder_suppression_reason")
    op.drop_column(_TABLE, "reminder_disposition")
