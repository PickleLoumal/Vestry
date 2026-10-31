"""Replace asset liquidity categories with one Boolean designation.

Revision ID: 20261022_0131
Revises: 20261021_0130
"""

import sqlalchemy as sa

from alembic import op

revision = "20261022_0131"
down_revision = "20261021_0130"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_accounts_financial_classification", "accounts", type_="check"
    )
    op.alter_column("accounts", "liquidity_class", new_column_name="is_liquid")
    # Convert in PostgreSQL without a per-account update loop or queued row triggers.
    # Keep the former liquid-asset membership, including previously unset assets.
    op.alter_column(
        "accounts",
        "is_liquid",
        type_=sa.Boolean(),
        existing_type=sa.String(32),
        postgresql_using="type = 'asset' AND (is_liquid IS NULL OR is_liquid IN ('cash', 'marketable', 'unclassified'))",
        nullable=False,
        server_default=sa.false(),
    )
    op.create_check_constraint(
        "ck_accounts_financial_classification",
        "accounts",
        "(type = 'asset' AND debt_class IS NULL) OR "
        "(type = 'liability' AND debt_class IN ('mortgage', 'other', 'unclassified')) OR "
        "(type = 'credit_card' AND debt_class IS NULL)",
    )
    # Setup drafts are mutable inputs, not historical evidence. Keep every other
    # field and account order; an explicit category takes precedence over an old flag.
    op.execute("""
        UPDATE user_onboarding
        SET draft = jsonb_set(draft, '{accounts}', (
            SELECT jsonb_agg(
                (account - 'liquidity_class') || jsonb_build_object('is_liquid',
                    COALESCE(account->>'account_type', 'asset') = 'asset' AND
                    CASE WHEN account->>'liquidity_class' IS NOT NULL
                         THEN account->>'liquidity_class' IN ('cash', 'marketable', 'unclassified')
                         ELSE COALESCE((account->>'is_liquid')::boolean, true) END)
                ORDER BY position)
            FROM jsonb_array_elements(draft->'accounts')
                WITH ORDINALITY AS items(account, position)
        ))
        WHERE jsonb_typeof(draft->'accounts') = 'array'
          AND jsonb_array_length(draft->'accounts') > 0
    """)


    # Only mutable, currently pending account proposals change shape. Approved
    # revisions and their historical execution/evidence snapshots stay intact.
    op.execute("""
        WITH translated AS (
            SELECT revision.revision_id,
                   COALESCE(revision.payload #>> '{fields,account_type}',
                            account.type, 'asset') = 'asset' AND
                   (revision.payload #>> '{fields,liquidity_class}' IS NULL OR
                    revision.payload #>> '{fields,liquidity_class}' IN
                        ('cash', 'marketable', 'unclassified')) AS liquid
            FROM proposal_revisions revision
            JOIN proposal_items item ON item.current_revision_id = revision.revision_id
                AND item.item_id = revision.item_id
            LEFT JOIN accounts account ON
                account.id::text = revision.payload->>'account_id'
            WHERE item.action_type = 'account_change'
              AND item.status = 'pending' AND revision.status = 'pending'
              AND revision.payload->'fields' ? 'liquidity_class'
        )
        UPDATE proposal_revisions revision SET
            payload = jsonb_set(revision.payload, '{fields}',
                ((revision.payload->'fields') - 'liquidity_class') ||
                jsonb_build_object('is_liquid', translated.liquid)),
            details = CASE WHEN revision.details->'fields' ? 'liquidity_class'
                THEN jsonb_set(revision.details, '{fields}',
                    ((revision.details->'fields') - 'liquidity_class') ||
                    jsonb_build_object('is_liquid', translated.liquid))
                ELSE revision.details END
        FROM translated WHERE translated.revision_id = revision.revision_id
    """)


def downgrade() -> None:
    op.drop_constraint(
        "ck_accounts_financial_classification", "accounts", type_="check"
    )
    op.alter_column("accounts", "is_liquid", server_default=None, nullable=True)
    op.alter_column(
        "accounts",
        "is_liquid",
        type_=sa.String(32),
        existing_type=sa.Boolean(),
        postgresql_using="CASE WHEN type <> 'asset' THEN NULL WHEN is_liquid THEN 'marketable' ELSE 'illiquid' END",
        new_column_name="liquidity_class",
    )
    op.create_check_constraint(
        "ck_accounts_financial_classification",
        "accounts",
        "(type = 'asset' AND liquidity_class IN ('cash', 'marketable', 'restricted', 'illiquid', 'unclassified') AND debt_class IS NULL) OR "
        "(type = 'liability' AND liquidity_class IS NULL AND debt_class IN ('mortgage', 'other', 'unclassified')) OR "
        "(type = 'credit_card' AND liquidity_class IS NULL AND debt_class IS NULL)",
    )
