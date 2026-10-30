"""Capture financial mutations and transaction sync from statement row sets."""

import sqlalchemy as sa

from alembic import op

revision = "20261016_0124"
down_revision = "20261016_0123"
branch_labels = None
depends_on = None


CAPTURE_SQL = """CREATE FUNCTION vestry_capture_financial_mutation_set() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    projection text;
    changed_rows text;
    affected_ledgers text;
    target_ledger uuid;
    transaction_column text;
BEGIN
    CASE TG_ARGV[0]
        WHEN 'direct' THEN projection := 'SELECT ledger_id FROM %s';
        WHEN 'account' THEN projection :=
            'SELECT p.ledger_id FROM %s c JOIN accounts p ON p.id = c.account_id';
        WHEN 'statement' THEN projection :=
            'SELECT p.ledger_id FROM %s c JOIN credit_card_statements p ON p.id = c.statement_id';
        WHEN 'subscription' THEN projection :=
            'SELECT p.ledger_id FROM %s c JOIN subscriptions p ON p.id = c.subscription_id';
    END CASE;
    IF TG_OP = 'INSERT' THEN
        changed_rows := 'SELECT * FROM changed_new';
        affected_ledgers := format(projection, 'changed_new');
    ELSIF TG_OP = 'DELETE' THEN
        changed_rows := 'SELECT * FROM changed_old';
        affected_ledgers := format(projection, 'changed_old');
    ELSE
        changed_rows := 'SELECT * FROM changed_old UNION ALL SELECT * FROM changed_new';
        affected_ledgers := format(projection, 'changed_old') || ' UNION ' ||
                            format(projection, 'changed_new');
    END IF;
    FOR target_ledger IN EXECUTE
        'SELECT DISTINCT ledger_id FROM (' || affected_ledgers ||
        ') affected WHERE ledger_id IS NOT NULL ORDER BY ledger_id'
    LOOP
        PERFORM vestry_record_financial_mutation(target_ledger, TG_ARGV[1]);
    END LOOP;

    IF TG_TABLE_NAME IN ('journal_entries', 'transaction_source_identities') OR
       (TG_TABLE_NAME = 'transactions' AND TG_OP = 'DELETE') THEN
        transaction_column := CASE WHEN TG_TABLE_NAME = 'transactions'
            THEN 'id' ELSE 'transaction_id' END;
        EXECUTE format(
            'INSERT INTO transaction_sync_revisions (ledger_id, transaction_id, revision)
             SELECT DISTINCT c.ledger_id, c.%I, f.revision
             FROM (%s) c
             JOIN ledgers l ON l.id = c.ledger_id
             JOIN ledger_mutation_frontiers f ON f.ledger_id = c.ledger_id
             ON CONFLICT (ledger_id, transaction_id) DO UPDATE SET revision = EXCLUDED.revision
             WHERE transaction_sync_revisions.revision IS DISTINCT FROM EXCLUDED.revision',
             transaction_column, changed_rows
        );
    END IF;
    RETURN NULL;
END $$;
"""


def _triggers(function):
    return list(
        op.get_bind()
        .execute(
            sa.text(
                "SELECT c.relname AS table_name, t.tgname AS name, t.tgtype, t.tgargs "
                "FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid "
                "JOIN pg_class c ON c.oid=t.tgrelid "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE p.proname=:function AND n.nspname=current_schema() "
                "AND c.relname <> 'ledgers' ORDER BY c.relname, t.tgname"
            ),
            {"function": function},
        )
        .mappings()
    )


def _arguments(row):
    return bytes(row["tgargs"]).rstrip(b"\0").decode().split("\0")


def upgrade():
    op.execute(CAPTURE_SQL)
    # Catalog identities are the installed notification owners. Replace each,
    # including later-added domain tables, without changing its event coverage.
    for trigger in _triggers("vestry_capture_financial_mutation"):
        table, name = trigger["table_name"], trigger["name"]
        resolver, family = _arguments(trigger)
        op.execute(f'DROP TRIGGER "{name}" ON "{table}"')
        for mask, event, transition in (
            (4, "INSERT", "NEW TABLE AS changed_new"),
            (16, "UPDATE", "OLD TABLE AS changed_old NEW TABLE AS changed_new"),
            (8, "DELETE", "OLD TABLE AS changed_old"),
        ):
            if trigger["tgtype"] & mask:
                op.execute(
                    f'CREATE TRIGGER "mutation_set_{table}_{event.lower()}" '
                    f'AFTER {event} ON "{table}" REFERENCING {transition} '
                    "FOR EACH STATEMENT EXECUTE FUNCTION "
                    f"vestry_capture_financial_mutation_set('{resolver}', '{family}', '{name}')"
                )
    for trigger in _triggers("vestry_capture_transaction_sync"):
        op.execute(f'DROP TRIGGER "{trigger["name"]}" ON "{trigger["table_name"]}"')
    op.execute("DROP FUNCTION vestry_capture_transaction_sync()")


def downgrade():
    definitions = {}
    for trigger in _triggers("vestry_capture_financial_mutation_set"):
        table, name = trigger["table_name"], trigger["name"]
        resolver, family, base = _arguments(trigger)
        event = name.rsplit("_", 1)[1]
        definition = definitions.setdefault(
            (table, base), {"events": [], "args": (resolver, family)}
        )
        definition["events"].append(event.upper())
        op.execute(f'DROP TRIGGER "{name}" ON "{table}"')
    for (table, name), definition in definitions.items():
        resolver, family = definition["args"]
        events = " OR ".join(definition["events"])
        op.execute(
            f'CREATE TRIGGER "{name}" AFTER {events} ON "{table}" FOR EACH ROW '
            f"EXECUTE FUNCTION vestry_capture_financial_mutation('{resolver}', '{family}')"
        )
    op.execute("DROP FUNCTION vestry_capture_financial_mutation_set()")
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
    for name, table, events in (
        ("journal", "journal_entries", "INSERT OR UPDATE OR DELETE"),
        ("identity", "transaction_source_identities", "INSERT OR UPDATE OR DELETE"),
        ("aggregate", "transactions", "DELETE"),
    ):
        op.execute(
            f"CREATE TRIGGER transaction_sync_{name} AFTER {events} ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION vestry_capture_transaction_sync()"
        )
