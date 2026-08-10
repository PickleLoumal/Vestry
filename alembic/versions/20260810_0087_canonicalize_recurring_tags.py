"""Canonicalize legacy tags on recurring-payment contracts.

Revision ID: 20260810_0087
Revises: 20260808_0086
Create Date: 2026-08-10
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "20260810_0087"
down_revision: str | None = "20260808_0086"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _canonicalize_tags(table: str) -> None:
    op.execute(
        f"""
        WITH expanded AS (
            SELECT row.id,
                   tag.ordinality,
                   CASE tag.value
                       WHEN 'fixed' THEN 'Fixed Expenses'
                       WHEN 'Fixed' THEN 'Fixed Expenses'
                       WHEN 'fixed expenses' THEN 'Fixed Expenses'
                       WHEN '固定' THEN 'Fixed Expenses'
                       WHEN '固定支出' THEN 'Fixed Expenses'
                       WHEN 'daily' THEN 'Daily Expenses'
                       WHEN 'Daily' THEN 'Daily Expenses'
                       WHEN 'daily expenses' THEN 'Daily Expenses'
                       WHEN '日常' THEN 'Daily Expenses'
                       WHEN '日常开支' THEN 'Daily Expenses'
                       WHEN 'exceptional' THEN 'Unexpected Expenses'
                       WHEN 'Exceptional' THEN 'Unexpected Expenses'
                       WHEN 'unexpected' THEN 'Unexpected Expenses'
                       WHEN 'Unexpected' THEN 'Unexpected Expenses'
                       WHEN 'unexpected expenses' THEN 'Unexpected Expenses'
                       WHEN '意外' THEN 'Unexpected Expenses'
                       WHEN '意外支出' THEN 'Unexpected Expenses'
                       ELSE tag.value
                   END AS normalized
            FROM {table} AS row
            CROSS JOIN LATERAL jsonb_array_elements_text(row.tags)
                WITH ORDINALITY AS tag(value, ordinality)
        ), deduplicated AS (
            SELECT id, normalized, MIN(ordinality) AS first_ordinality
            FROM expanded
            GROUP BY id, normalized
        ), normalized AS (
            SELECT row.id,
                   COALESCE(
                       jsonb_agg(deduplicated.normalized ORDER BY deduplicated.first_ordinality)
                           FILTER (WHERE deduplicated.normalized IS NOT NULL),
                       '[]'::jsonb
                   ) AS tags
            FROM {table} AS row
            LEFT JOIN deduplicated ON deduplicated.id = row.id
            GROUP BY row.id
        )
        UPDATE {table} AS row
        SET tags = normalized.tags
        FROM normalized
        WHERE normalized.id = row.id
          AND row.tags IS DISTINCT FROM normalized.tags
        """
    )


def upgrade() -> None:
    _canonicalize_tags("installments")
    _canonicalize_tags("subscriptions")


def downgrade() -> None:
    # Canonical tags are valid on the previous schema. Reversing this repair
    # would reintroduce values rejected by both versions of the runtime.
    pass
