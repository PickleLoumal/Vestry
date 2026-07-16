"""Backfill journal rows for unambiguous legacy transaction projections.

Revision ID: 20260716_0050
Revises: 20260716_0049
Create Date: 2026-07-16
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260716_0050"
down_revision = "20260716_0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Ambiguous FX rows remain projections with no journal and are surfaced by
    # the ledger-integrity command. No rate or settlement amount is invented.
    op.execute(
        sa.text(
            """
            CREATE TEMPORARY TABLE safe_legacy_journal_backfill
            ON COMMIT DROP
            AS
            SELECT
                transaction.id AS transaction_id,
                gen_random_uuid() AS journal_entry_id
            FROM transactions AS transaction
            JOIN accounts AS source_account
              ON source_account.id = transaction.account_id
            LEFT JOIN accounts AS counter_account
              ON counter_account.id = transaction.counter_account_id
            WHERE transaction.journal_entry_id IS NULL
              AND transaction.amount > 0
              AND transaction.currency = source_account.currency
              AND (
                  (
                      transaction.type IN ('expense', 'income')
                      AND transaction.counter_account_id IS NULL
                  )
                  OR (
                      transaction.type = 'transfer'
                      AND transaction.counter_account_id IS NOT NULL
                      AND transaction.account_id <> transaction.counter_account_id
                      AND counter_account.currency = transaction.currency
                  )
              )
            """
        )
    )
    op.create_index(
        "ix_safe_legacy_journal_backfill_transaction",
        "safe_legacy_journal_backfill",
        ["transaction_id"],
        unique=True,
    )

    op.execute(
        sa.text(
            """
            INSERT INTO journal_entries (
                id,
                ledger_id,
                entry_kind,
                occurred_at,
                description,
                primary_category_id,
                source_type,
                source_id,
                external_ref,
                status,
                created_at
            )
            SELECT
                backfill.journal_entry_id,
                transaction.ledger_id,
                transaction.type,
                transaction.date,
                transaction.description,
                transaction.category_id,
                'legacy_transaction_backfill',
                transaction.id::text,
                transaction.external_ref,
                'posted',
                transaction.created_at
            FROM safe_legacy_journal_backfill AS backfill
            JOIN transactions AS transaction
              ON transaction.id = backfill.transaction_id
            """
        )
    )

    op.execute(
        sa.text(
            """
            INSERT INTO postings (
                id,
                journal_entry_id,
                account_id,
                posting_role,
                amount_signed,
                currency,
                category_id,
                created_at
            )
            SELECT
                gen_random_uuid(),
                backfill.journal_entry_id,
                transaction.account_id,
                CASE
                    WHEN transaction.type = 'expense' THEN 'settlement'
                    ELSE 'primary'
                END,
                CASE
                    WHEN transaction.type = 'expense' THEN -transaction.amount
                    WHEN transaction.type = 'income' THEN transaction.amount
                END,
                transaction.currency,
                NULL::uuid,
                transaction.created_at
            FROM safe_legacy_journal_backfill AS backfill
            JOIN transactions AS transaction
              ON transaction.id = backfill.transaction_id
            WHERE transaction.type IN ('expense', 'income')
            """
        )
    )

    op.execute(
        sa.text(
            """
            INSERT INTO postings (
                id,
                journal_entry_id,
                account_id,
                posting_role,
                amount_signed,
                currency,
                category_id,
                created_at
            )
            SELECT
                gen_random_uuid(),
                backfill.journal_entry_id,
                transaction.account_id,
                'source',
                -transaction.amount,
                transaction.currency,
                NULL::uuid,
                transaction.created_at
            FROM safe_legacy_journal_backfill AS backfill
            JOIN transactions AS transaction
              ON transaction.id = backfill.transaction_id
            WHERE transaction.type = 'transfer'
            UNION ALL
            SELECT
                gen_random_uuid(),
                backfill.journal_entry_id,
                transaction.counter_account_id,
                'destination',
                transaction.amount,
                transaction.currency,
                NULL::uuid,
                transaction.created_at
            FROM safe_legacy_journal_backfill AS backfill
            JOIN transactions AS transaction
              ON transaction.id = backfill.transaction_id
            WHERE transaction.type = 'transfer'
            """
        )
    )

    op.execute(
        sa.text(
            """
            UPDATE transactions AS transaction
            SET journal_entry_id = backfill.journal_entry_id,
                source_type = 'legacy_transaction_backfill',
                source_id = transaction.id::text
            FROM safe_legacy_journal_backfill AS backfill
            WHERE transaction.id = backfill.transaction_id
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE transactions AS transaction
            SET journal_entry_id = NULL,
                source_type = NULL,
                source_id = NULL
            FROM journal_entries AS journal
            WHERE transaction.journal_entry_id = journal.id
              AND journal.source_type = 'legacy_transaction_backfill'
            """
        )
    )
    op.execute(
        sa.text(
            """
            DELETE FROM journal_entries
            WHERE source_type = 'legacy_transaction_backfill'
            """
        )
    )
