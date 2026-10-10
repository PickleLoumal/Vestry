"""Index transaction changes at the existing commit-ordered Ledger frontier."""

import sqlalchemy as sa

from alembic import op

revision = "20261010_0117"
down_revision = "20261010_0116"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("journal_entries", sa.Column("mutation_fingerprint", sa.String(64)))
    op.execute("""
        CREATE TABLE transaction_sync_revisions (
            ledger_id uuid NOT NULL REFERENCES ledgers(id) ON DELETE CASCADE,
            transaction_id uuid NOT NULL,
            revision bigint NOT NULL,
            PRIMARY KEY (ledger_id, transaction_id)
        );
    """)
    op.execute("""
        CREATE INDEX ix_transaction_sync_revision
            ON transaction_sync_revisions (ledger_id, revision, transaction_id);
    """)
    op.execute("ALTER TABLE transaction_sync_revisions ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY transaction_sync_revisions_owner_all ON transaction_sync_revisions
        USING (EXISTS (SELECT 1 FROM ledgers WHERE ledgers.id = ledger_id
            AND ledgers.owner_user_id = current_setting('app.current_user_id', true)))
        WITH CHECK (EXISTS (SELECT 1 FROM ledgers WHERE ledgers.id = ledger_id
            AND ledgers.owner_user_id = current_setting('app.current_user_id', true)))
    """)
    op.execute("""
        INSERT INTO transaction_sync_revisions
            SELECT t.ledger_id, t.id, f.revision
            FROM transactions t JOIN ledger_mutation_frontiers f ON f.ledger_id = t.ledger_id;
    """)
    op.execute("""
        CREATE FUNCTION vestry_capture_transaction_sync() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE
            row_data jsonb;
            target_ledger uuid;
            target_transaction uuid;
            frontier bigint;
        BEGIN
            row_data := CASE WHEN TG_OP = 'DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END;
            target_ledger := (row_data->>'ledger_id')::uuid;
            target_transaction := (CASE WHEN TG_TABLE_NAME = 'transactions'
                THEN row_data->>'id' ELSE row_data->>'transaction_id' END)::uuid;
            -- Reuses the existing one-per-transaction frontier and lock. The
            -- second call in the same DB transaction does not increment it.
            PERFORM vestry_record_financial_mutation(target_ledger, 'transactions');
            SELECT revision INTO frontier FROM ledger_mutation_frontiers
                WHERE ledger_id = target_ledger;
            IF frontier IS NOT NULL AND EXISTS (SELECT 1 FROM ledgers WHERE id = target_ledger) THEN
                INSERT INTO transaction_sync_revisions VALUES (target_ledger, target_transaction, frontier)
                ON CONFLICT (ledger_id, transaction_id) DO UPDATE SET revision = EXCLUDED.revision;
            END IF;
            RETURN NULL;
        END $$;
    """)
    op.execute("""
        CREATE TRIGGER transaction_sync_journal AFTER INSERT OR UPDATE OR DELETE ON journal_entries
            FOR EACH ROW EXECUTE FUNCTION vestry_capture_transaction_sync();
    """)
    op.execute("""
        CREATE TRIGGER transaction_sync_identity AFTER INSERT OR UPDATE OR DELETE ON transaction_source_identities
            FOR EACH ROW EXECUTE FUNCTION vestry_capture_transaction_sync();
    """)
    op.execute("""
        CREATE TRIGGER transaction_sync_aggregate AFTER DELETE ON transactions
            FOR EACH ROW EXECUTE FUNCTION vestry_capture_transaction_sync();
    """)


def downgrade() -> None:
    for trigger, table in (
        ("transaction_sync_journal", "journal_entries"),
        ("transaction_sync_identity", "transaction_source_identities"),
        ("transaction_sync_aggregate", "transactions"),
    ):
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
    op.execute("DROP FUNCTION vestry_capture_transaction_sync()")
    op.drop_table("transaction_sync_revisions")
    op.drop_column("journal_entries", "mutation_fingerprint")
