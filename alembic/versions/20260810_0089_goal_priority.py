"""Replace Goal importance with five-level priority.

Revision ID: 20260810_0089
Revises: 20260810_0088
Create Date: 2026-08-10
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "20260810_0089"
down_revision: str | None = "20260810_0088"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_goal_definition_revisions_importance_valid",
        "goal_definition_revisions",
        type_="check",
    )
    op.alter_column(
        "goal_definition_revisions",
        "importance",
        new_column_name="priority",
    )
    op.execute(
        """
        ALTER TABLE goal_definition_revisions
        ALTER COLUMN priority DROP DEFAULT,
        ALTER COLUMN priority TYPE VARCHAR(32)
          USING (
            CASE priority
              WHEN 'essential' THEN 'high'
              WHEN 'standard' THEN 'medium'
              WHEN 'aspirational' THEN 'low'
              ELSE 'none'
            END
          )::VARCHAR(32),
        ALTER COLUMN priority SET DEFAULT 'none'
        """
    )
    op.create_check_constraint(
        "ck_goal_definition_revisions_priority_valid",
        "goal_definition_revisions",
        "priority IN ('none', 'urgent', 'high', 'medium', 'low')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_goal_definition_revisions_priority_valid",
        "goal_definition_revisions",
        type_="check",
    )
    op.execute(
        """
        ALTER TABLE goal_definition_revisions
        ALTER COLUMN priority DROP DEFAULT,
        ALTER COLUMN priority TYPE VARCHAR(32)
          USING (
            CASE priority
              WHEN 'urgent' THEN 'essential'
              WHEN 'high' THEN 'essential'
              WHEN 'medium' THEN 'standard'
              WHEN 'low' THEN 'aspirational'
              ELSE 'standard'
            END
          )::VARCHAR(32),
        ALTER COLUMN priority SET DEFAULT 'standard'
        """
    )
    op.alter_column(
        "goal_definition_revisions",
        "priority",
        new_column_name="importance",
    )
    op.create_check_constraint(
        "ck_goal_definition_revisions_importance_valid",
        "goal_definition_revisions",
        "importance IN ('essential', 'standard', 'aspirational')",
    )
