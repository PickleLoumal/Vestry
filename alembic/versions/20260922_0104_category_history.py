"""Freeze booking-time category ancestry and retain archived category identities.

Revision ID: 20260922_0104
Revises: 20260920_0103
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260922_0104"
down_revision = "20260920_0103"
branch_labels = None
depends_on = None

SNAPSHOT_SQL = r"""
CREATE FUNCTION vestry_category_snapshot(owner_id uuid, category_id uuid, allow_archived boolean DEFAULT false)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE c categories; p categories;
BEGIN
    IF category_id IS NULL THEN RETURN NULL; END IF;
    PERFORM 1 FROM ledgers WHERE id = owner_id FOR SHARE;
    SELECT * INTO c FROM categories WHERE id = category_id AND ledger_id = owner_id;
    IF c.id IS NULL OR (c.archived_at IS NOT NULL AND NOT allow_archived) THEN
        RAISE EXCEPTION 'Category is missing or archived';
    END IF;
    IF c.parent_id IS NOT NULL THEN
        SELECT * INTO p FROM categories WHERE id = c.parent_id AND ledger_id = owner_id;
        IF p.id IS NULL OR (p.archived_at IS NOT NULL AND NOT allow_archived) THEN
            RAISE EXCEPTION 'Parent category is missing or archived';
        END IF;
    END IF;
    RETURN jsonb_build_object('id', c.id, 'name', c.name, 'type', c.type,
        'parent_id', c.parent_id, 'root_id', COALESCE(p.id, c.id),
        'root_name', COALESCE(p.name, c.name),
        'path', CASE WHEN p.id IS NULL THEN c.name ELSE p.name || ' / ' || c.name END,
        'icon_key', c.icon_key);
END $$;
-- statement
ALTER TABLE postings DISABLE TRIGGER postings_revision_immutability;
-- statement
UPDATE postings p SET category_snapshot = vestry_category_snapshot(p.ledger_id, COALESCE(p.category_id, j.primary_category_id), true)
FROM journal_entries j WHERE j.id = p.journal_entry_id;
-- statement
UPDATE budgets SET category_snapshot = vestry_category_snapshot(ledger_id, COALESCE(scope_ref_id, category_id), true)
WHERE scope_type = 'category';
-- statement
-- Drain deferred journal/FK checks from the backfill before changing triggers.
SET CONSTRAINTS ALL IMMEDIATE;
-- statement
ALTER TABLE postings ENABLE TRIGGER postings_revision_immutability;
-- statement
CREATE FUNCTION capture_vestry_category_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE current_journal journal_entries; saved jsonb; target_category uuid;
BEGIN
    IF TG_TABLE_NAME = 'postings' THEN
        SELECT * INTO current_journal FROM journal_entries WHERE id = NEW.journal_entry_id;
        target_category = COALESCE(NEW.category_id, current_journal.primary_category_id);
        SELECT p.category_snapshot INTO saved FROM postings p
        JOIN journal_entries j ON j.id = p.journal_entry_id
        WHERE j.id = current_journal.supersedes_journal_entry_id
          AND COALESCE(p.category_id, j.primary_category_id) IS NOT DISTINCT FROM target_category
          AND p.posting_role = NEW.posting_role;
        NEW.category_snapshot = COALESCE(saved, vestry_category_snapshot(NEW.ledger_id, target_category));
    ELSIF NEW.scope_type = 'category' AND NEW.category_snapshot IS NULL THEN
        NEW.category_snapshot = vestry_category_snapshot(NEW.ledger_id, COALESCE(NEW.scope_ref_id, NEW.category_id));
    END IF;
    RETURN NEW;
END $$;
-- statement
CREATE TRIGGER category_snapshot_capture BEFORE INSERT ON postings
FOR EACH ROW EXECUTE FUNCTION capture_vestry_category_snapshot();
-- statement
CREATE TRIGGER category_snapshot_capture BEFORE INSERT ON budgets
FOR EACH ROW EXECUTE FUNCTION capture_vestry_category_snapshot();
"""

VIEW_SQL = r"""CREATE OR REPLACE VIEW current_transactions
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
               source_posting.category_snapshot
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


def upgrade() -> None:
    op.add_column("categories", sa.Column("archived_at", sa.DateTime(timezone=True)))
    for name, predicate, columns in (
        (
            "ux_categories_root_name_per_type",
            "parent_id IS NULL AND archived_at IS NULL",
            ["ledger_id", "type", sa.text("lower(btrim(name))")],
        ),
        (
            "ux_categories_child_name_per_parent",
            "parent_id IS NOT NULL AND archived_at IS NULL",
            ["ledger_id", "type", "parent_id", sa.text("lower(btrim(name))")],
        ),
    ):
        op.drop_index(name, table_name="categories")
        op.create_index(
            name,
            "categories",
            columns,
            unique=True,
            postgresql_where=sa.text(predicate),
        )
    for table in ("postings", "budgets"):
        op.add_column(table, sa.Column("category_snapshot", postgresql.JSONB()))
    for statement in SNAPSHOT_SQL.split("-- statement"):
        if statement.strip():
            op.execute(statement)
    op.execute(VIEW_SQL)


def downgrade() -> None:
    raise RuntimeError(
        "Category history cannot be discarded; restore a verified backup to downgrade"
    )
