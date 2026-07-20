"""Add total tokens and per-request cost accounting.

Revision ID: 20260718_0056
Revises: 20260718_0055
Create Date: 2026-07-18
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260718_0056"
down_revision = "20260718_0055"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_usage_events",
        sa.Column("total_tokens", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.add_column(
        "ai_usage_events",
        sa.Column("cost_usd_ticks", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "ai_usage_events",
        sa.Column("cost_source", sa.String(length=16), nullable=True),
    )

    op.execute(
        """
        UPDATE ai_usage_events
        SET total_tokens = input_tokens + output_tokens
            + CASE WHEN provider = 'gemini' THEN reasoning_tokens ELSE 0 END
        """
    )
    op.execute(
        """
        UPDATE ai_usage_events
        SET cost_usd_ticks = CASE
            WHEN provider = 'glm' AND lower(model) IN ('glm-5.2', 'glm-5.1')
                THEN GREATEST(input_tokens - cached_input_tokens, 0) * 14000
                    + LEAST(cached_input_tokens, input_tokens) * 2600
                    + output_tokens * 44000
            WHEN provider = 'glm' AND lower(model) = 'glm-4.7-flash'
                THEN 0
            WHEN provider = 'glm' AND lower(model) = 'glm-4.7-flashx'
                THEN GREATEST(input_tokens - cached_input_tokens, 0) * 700
                    + LEAST(cached_input_tokens, input_tokens) * 100
                    + output_tokens * 4000
            WHEN provider = 'gemini' AND lower(model) = 'gemini-3.5-flash'
                THEN GREATEST(input_tokens - cached_input_tokens, 0) * 15000
                    + LEAST(cached_input_tokens, input_tokens) * 1500
                    + (output_tokens + reasoning_tokens) * 90000
            WHEN provider = 'gemini' AND lower(model) = 'gemini-3-flash-preview'
                THEN GREATEST(input_tokens - cached_input_tokens, 0) * 5000
                    + LEAST(cached_input_tokens, input_tokens) * 500
                    + (output_tokens + reasoning_tokens) * 30000
            WHEN provider = 'xai' AND lower(model) IN (
                'grok-4.3',
                'grok-4.3-latest',
                'grok-4-1-fast-reasoning',
                'grok-4-1-fast-reasoning-latest'
            ) AND input_tokens > 200000
                THEN GREATEST(input_tokens - cached_input_tokens, 0) * 25000
                    + LEAST(cached_input_tokens, input_tokens) * 4000
                    + output_tokens * 50000
            WHEN provider = 'xai' AND lower(model) IN (
                'grok-4.3',
                'grok-4.3-latest',
                'grok-4-1-fast-reasoning',
                'grok-4-1-fast-reasoning-latest'
            )
                THEN GREATEST(input_tokens - cached_input_tokens, 0) * 12500
                    + LEAST(cached_input_tokens, input_tokens) * 2000
                    + output_tokens * 25000
            WHEN provider = 'xai' AND lower(model) IN ('grok-4.5', 'grok-4.5-latest')
                AND input_tokens > 200000
                THEN GREATEST(input_tokens - cached_input_tokens, 0) * 40000
                    + LEAST(cached_input_tokens, input_tokens) * 10000
                    + output_tokens * 120000
            WHEN provider = 'xai' AND lower(model) IN ('grok-4.5', 'grok-4.5-latest')
                THEN GREATEST(input_tokens - cached_input_tokens, 0) * 20000
                    + LEAST(cached_input_tokens, input_tokens) * 5000
                    + output_tokens * 60000
            ELSE NULL
        END
        """
    )
    op.execute(
        """
        UPDATE ai_usage_events
        SET cost_source = 'estimated'
        WHERE cost_usd_ticks IS NOT NULL
        """
    )

    op.create_check_constraint(
        "ck_ai_usage_total_nonnegative",
        "ai_usage_events",
        "total_tokens >= 0",
    )
    op.create_check_constraint(
        "ck_ai_usage_cost_nonnegative",
        "ai_usage_events",
        "cost_usd_ticks IS NULL OR cost_usd_ticks >= 0",
    )
    op.create_check_constraint(
        "ck_ai_usage_cost_source",
        "ai_usage_events",
        "(cost_usd_ticks IS NULL AND cost_source IS NULL) OR "
        "(cost_usd_ticks IS NOT NULL AND cost_source IN ('actual', 'estimated'))",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_ai_usage_cost_source", "ai_usage_events", type_="check"
    )
    op.drop_constraint(
        "ck_ai_usage_cost_nonnegative", "ai_usage_events", type_="check"
    )
    op.drop_constraint(
        "ck_ai_usage_total_nonnegative", "ai_usage_events", type_="check"
    )
    op.drop_column("ai_usage_events", "cost_source")
    op.drop_column("ai_usage_events", "cost_usd_ticks")
    op.drop_column("ai_usage_events", "total_tokens")
