"""Persist transaction notes on immutable journal revisions."""

import sqlalchemy as sa

from alembic import op

revision = "20261016_0122_vql"
down_revision = "20261013_0121"
branch_labels = None
depends_on = None

VIEW_SQL = """CREATE OR REPLACE VIEW current_transactions
        WITH (security_invoker = true, security_barrier = true)
        AS
        SELECT transaction.id,
               transaction.ledger_id,
               source_posting.account_id,
               destination_posting.account_id AS counter_account_id,
               journal.primary_category_id AS category_id,
               journal.id AS journal_entry_id,
               journal.entry_kind,
               abs(source_posting.amount_signed)::numeric(24, 4) AS amount,
               source_posting.currency,
               CASE
                   WHEN journal.entry_kind = 'income' THEN 'income'
                   WHEN journal.entry_kind IN (
                       'transfer', 'fx_exchange', 'reconciliation'
                   ) THEN 'transfer'
                   ELSE 'expense'
               END::varchar(32) AS type,
               journal.occurred_at AS date,
               journal.description,
               journal.tags,
               journal.external_ref,
               COALESCE(
                   source_identity.provider,
                   'transaction'
               )::varchar(64) AS source_type,
               COALESCE(
                   source_identity.entity_id,
                   transaction.id::text
               )::varchar(255) AS source_id,
               transaction.idempotency_key,
               transaction.request_fingerprint,
               journal.exclude_from_budget,
               journal.exclude_from_ei,
               transaction.created_at,
               source_posting.category_snapshot{notes}
        FROM transactions AS transaction
        JOIN journal_entries AS journal
          ON journal.transaction_id = transaction.id
         AND journal.ledger_id = transaction.ledger_id
         AND journal.status = 'posted'
        JOIN LATERAL (
            SELECT posting.account_id,
                   posting.amount_signed,
                   posting.currency,
                   posting.category_snapshot
            FROM postings AS posting
            WHERE posting.journal_entry_id = journal.id
              AND posting.ledger_id = journal.ledger_id
              AND posting.posting_role IN (
                  'source', 'settlement', 'primary'
              )
            ORDER BY CASE posting.posting_role
                WHEN 'source' THEN 0
                WHEN 'settlement' THEN 1
                ELSE 2
            END
            LIMIT 1
        ) AS source_posting ON true
        LEFT JOIN postings AS destination_posting
          ON destination_posting.journal_entry_id = journal.id
         AND destination_posting.ledger_id = journal.ledger_id
         AND destination_posting.posting_role = 'destination'
        LEFT JOIN transaction_source_identities AS source_identity
          ON source_identity.transaction_id = transaction.id
         AND source_identity.ledger_id = transaction.ledger_id
         AND source_identity.is_primary = true;"""


IMMUTABILITY_SQL = """CREATE OR REPLACE FUNCTION enforce_vestry_journal_revision_immutability()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF current_setting(
                       'app.vestry_maintenance_purge_ledger_id',
                       true
                   ) = OLD.ledger_id::text
                   AND vestry_maintenance_purge_is_authorized() THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION
                    'Journal revisions are immutable; void the current revision or use the restricted maintenance purge';
            END IF;
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'posted'
                   OR NEW.status_changed_at IS NOT NULL
                   OR NEW.status_change_reason IS NOT NULL THEN
                    RAISE EXCEPTION
                        'new Journal revisions must begin posted without lifecycle metadata';
                END IF;
                RETURN NEW;
            END IF;

            IF to_jsonb(NEW) - ARRAY['status', 'status_changed_at', 'status_change_reason', 'mutation_fingerprint']
               IS DISTINCT FROM
               to_jsonb(OLD) - ARRAY['status', 'status_changed_at', 'status_change_reason', 'mutation_fingerprint'] THEN
                RAISE EXCEPTION
                    'Journal revision economics and classification are immutable; append a successor revision';
            END IF;

            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status <> 'posted'
                   OR NEW.status NOT IN ('superseded', 'voided')
                   OR NEW.status_changed_at IS NULL
                   OR NEW.status_changed_at IS NOT DISTINCT FROM
                      OLD.status_changed_at
                   OR COALESCE(btrim(NEW.status_change_reason), '') = ''
                   OR NEW.status_change_reason IS NOT DISTINCT FROM
                      OLD.status_change_reason THEN
                    RAISE EXCEPTION
                        'Journal lifecycle only permits posted to superseded/voided with new audit metadata';
                END IF;
            ELSIF NEW.status_changed_at IS DISTINCT FROM OLD.status_changed_at
               OR NEW.status_change_reason IS DISTINCT FROM
                  OLD.status_change_reason THEN
                RAISE EXCEPTION
                    'Journal lifecycle metadata is immutable without a status transition';
            END IF;
            RETURN NEW;
        END
        $$;"""


def upgrade():
    op.add_column("journal_entries", sa.Column("notes", sa.Text(), nullable=True))
    op.execute(VIEW_SQL.format(notes=", journal.notes"))
    op.execute(IMMUTABILITY_SQL)


def downgrade():
    op.execute("DROP VIEW current_transactions")
    op.execute(VIEW_SQL.format(notes=""))
    op.execute("GRANT SELECT ON current_transactions TO vestry_credit_runtime")
    op.drop_column("journal_entries", "notes")
