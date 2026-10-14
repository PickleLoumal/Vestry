"""Preserve imported balance semantics at the source identity boundary."""

import sqlalchemy as sa

from alembic import op

revision = "20261013_0118"
down_revision = "20261010_0117"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "transaction_source_identities",
        sa.Column(
            "record_kind", sa.String(32), nullable=False, server_default="transaction"
        ),
    )
    op.create_check_constraint(
        "ck_transaction_source_record_kind",
        "transaction_source_identities",
        "record_kind IN ('transaction', 'balance_adjustment')",
    )
    # Recover only explicit, approved provenance. Amount, description and date
    # similarity are not enough to reclassify a historical financial event.
    # The schema migration holds the table lock; only the newly introduced
    # metadata column is backfilled. Identity and all financial rows are intact.
    op.execute(
        "ALTER TABLE transaction_source_identities DISABLE TRIGGER transaction_source_identity_immutability"
    )
    op.execute("""
        UPDATE transaction_source_identities s SET record_kind = 'balance_adjustment'
        WHERE EXISTS (
            SELECT 1 FROM proposal_revisions r
            JOIN proposal_items i ON i.item_id = r.item_id
            JOIN proposal_groups g ON g.group_id = i.group_id
            JOIN ledgers l ON l.id = s.ledger_id
            WHERE r.status = 'approved' AND g.actor = l.owner_user_id
            AND r.payload->'import_source'->>'record_kind' = 'balance_adjustment'
            AND 'csv:' || (r.payload->'import_source'->>'provider') = s.provider
            AND r.payload->'import_source'->>'external_id' = s.external_id
            AND r.payload->>'source_account_id' = s.source_account_id::text
        )
    """)
    op.execute(
        "ALTER TABLE transaction_source_identities ENABLE TRIGGER transaction_source_identity_immutability"
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_transaction_source_record_kind", "transaction_source_identities"
    )
    op.drop_column("transaction_source_identities", "record_kind")
