"""Use explicit savings-rate metric IDs in goals.

Revision ID: 20260721_0062
Revises: 20260720_0061
Create Date: 2026-07-21
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "20260721_0062"
down_revision: str | None = "20260720_0061"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rewrite_metric_object(column: str, table: str, source: str, target: str) -> None:
    op.execute(
        f"""
        UPDATE {table}
        SET {column} = jsonb_set({column}, '{{metric_id}}', to_jsonb('{target}'::text))
        WHERE {column}->>'metric_id' = '{source}'
        """
    )


def _rewrite_metric_array(column: str, table: str, source: str, target: str) -> None:
    op.execute(
        f"""
        UPDATE {table} AS owner
        SET {column} = (
            SELECT COALESCE(
                jsonb_agg(
                    CASE
                        WHEN item.value->>'metric_id' = '{source}'
                        THEN jsonb_set(
                            item.value,
                            '{{metric_id}}',
                            to_jsonb('{target}'::text)
                        )
                        ELSE item.value
                    END
                    ORDER BY item.ordinality
                ),
                '[]'::jsonb
            ) AS value
            FROM jsonb_array_elements(owner.{column})
                WITH ORDINALITY AS item(value, ordinality)
        )
        WHERE EXISTS (
            SELECT 1
            FROM jsonb_array_elements(owner.{column}) AS candidate
            WHERE candidate->>'metric_id' = '{source}'
        )
        """
    )


def _rewrite(source: str, target: str) -> None:
    for old in (source, f"metrics.{source}"):
        _rewrite_metric_object("primary_metric", "goals", old, target)
        _rewrite_metric_array("guardrails", "goals", old, target)
        _rewrite_metric_object(
            "primary_metric_value", "goal_evaluation_snapshots", old, target
        )
        _rewrite_metric_array(
            "guardrail_values", "goal_evaluation_snapshots", old, target
        )


def upgrade() -> None:
    _rewrite("savings_rate", "savings_rate_percent")


def downgrade() -> None:
    _rewrite("savings_rate_percent", "savings_rate")
