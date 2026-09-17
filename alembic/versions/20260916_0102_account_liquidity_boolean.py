"""Classify existing unknown accounts as liquid and require boolean liquidity."""

import sqlalchemy as sa

from alembic import op

revision = "20260916_0102"
down_revision = "20260916_0101"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE accounts SET is_liquid = true WHERE is_liquid IS NULL")
    # 0085 installs this deferred constraint trigger on every account update.
    # Validate the queued events before DDL, without committing the backfill or
    # disabling journal integrity checks. Restore its normal timing afterwards.
    op.execute("SET CONSTRAINTS accounts_journal_shape_gate IMMEDIATE")
    op.alter_column(
        "accounts",
        "is_liquid",
        existing_type=sa.Boolean(),
        nullable=False,
        server_default=sa.true(),
    )
    op.execute("SET CONSTRAINTS accounts_journal_shape_gate DEFERRED")
    # Persisted setup drafts follow the same one-time policy, retaining explicit
    # false values, account order and every other draft field.
    op.execute("""
        UPDATE user_onboarding
        SET draft = jsonb_set(draft, '{accounts}', (
            SELECT jsonb_agg(
                CASE WHEN account->'is_liquid' IS NULL
                       OR account->'is_liquid' = 'null'::jsonb
                     THEN account || '{"is_liquid": true}'::jsonb
                     ELSE account END
                ORDER BY position
            )
            FROM jsonb_array_elements(draft->'accounts')
                WITH ORDINALITY AS items(account, position)
        ))
        WHERE jsonb_typeof(draft->'accounts') = 'array'
          AND jsonb_array_length(draft->'accounts') > 0
    """)


def downgrade() -> None:
    # A downgrade cannot reconstruct which true values were previously unknown.
    op.alter_column(
        "accounts",
        "is_liquid",
        existing_type=sa.Boolean(),
        nullable=True,
        server_default=None,
    )
