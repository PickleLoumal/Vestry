"""Add the commit-ordered Ledger mutation frontier and Mission outbox.

Missions read live Ledger data and record the frontier revision they were
computed against; no Ledger rows are copied.

Revision ID: 20260827_0093
Revises: 20260821_0092
Create Date: 2026-08-27
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260827_0093"
down_revision: str | None = "20260821_0092"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


FINANCIAL_MUTATION_TRIGGER_SPECS = (
    ("ledgers", "ledger", "ledger"),
    ("accounts", "accounts", "direct"),
    ("credit_card_profiles", "accounts", "account"),
    ("categories", "categories", "direct"),
    ("transactions", "transactions", "direct"),
    ("journal_entries", "transactions", "direct"),
    ("postings", "transactions", "direct"),
    ("fx_execution_contexts", "transactions", "direct"),
    ("transaction_source_identities", "transactions", "direct"),
    ("fx_rates", "fx_rates", "direct"),
    ("account_reconciliations", "reconciliations", "direct"),
    ("budgets", "budgets", "direct"),
    ("credit_card_statements", "credit_card_statements", "direct"),
    (
        "credit_card_statement_payments",
        "credit_card_statements",
        "statement",
    ),
    ("subscriptions", "subscriptions", "direct"),
    (
        "subscription_schedule_revisions",
        "subscriptions",
        "subscription",
    ),
    (
        "subscription_occurrence_bindings",
        "subscriptions",
        "subscription",
    ),
    ("subscription_pauses", "subscriptions", "subscription"),
    ("installments", "installments", "direct"),
    ("installment_payment_requests", "installments", "direct"),
    ("installment_confirmations", "installments", "direct"),
    ("goals", "goals", "direct"),
    ("goal_definition_revisions", "goals", "direct"),
    ("goal_lifecycle_events", "goals", "direct"),
    ("goal_factor_rules", "goals", "direct"),
    ("goal_funding_bindings", "goals", "direct"),
    ("goal_funding_binding_events", "goals", "direct"),
    ("goal_funding_rules", "goals", "direct"),
    ("goal_assessment_snapshots", "goals", "direct"),
    ("goal_funding_sources", "goals", "direct"),
    ("goal_funding_occurrence_bindings", "goals", "direct"),
)


def _enable_owner_policy(table: str, predicate: str) -> None:
    # ENABLE only, matching 20260527_0033: the table-owning application role
    # bypasses the policy, so unscoped writers (imports, data migrations,
    # background jobs) keep working and the mutation trigger never becomes a
    # write barrier on the Ledger itself.
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {table}_owner_all ON {table}")
    op.execute(
        f"""
        CREATE POLICY {table}_owner_all
        ON {table}
        FOR ALL
        USING ({predicate})
        WITH CHECK ({predicate})
        """
    )


def _create_tables() -> None:
    op.create_table(
        "ledger_mutation_frontiers",
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "revision >= 0",
            name="ck_ledger_mutation_frontiers_revision_nonnegative",
        ),
        sa.PrimaryKeyConstraint("ledger_id"),
    )
    op.create_table(
        "mission_ledger_event_outbox",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        # Deliberately no Ledger FK: a final delete event must survive deletion.
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("frontier_revision", sa.BigInteger(), nullable=False),
        sa.Column("origin_xid", sa.String(length=32), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
        sa.Column("lease_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "frontier_revision > 0",
            name="ck_mission_ledger_event_outbox_revision_positive",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_mission_ledger_event_outbox_attempts_nonnegative",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(payload) = 'object'",
            name="ck_mission_ledger_event_outbox_payload_object",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "ledger_id",
            "frontier_revision",
            name="uq_mission_ledger_event_outbox_revision",
        ),
        sa.UniqueConstraint(
            "ledger_id",
            "origin_xid",
            name="uq_mission_ledger_event_outbox_origin_xid",
        ),
    )
    op.create_index(
        "ix_mission_ledger_event_outbox_user_id",
        "mission_ledger_event_outbox",
        ["user_id"],
    )
    op.create_index(
        "ix_mission_ledger_event_outbox_ledger_id",
        "mission_ledger_event_outbox",
        ["ledger_id"],
    )
    op.create_index(
        "ix_mission_ledger_event_outbox_pending",
        "mission_ledger_event_outbox",
        ["lease_expires_at", "frontier_revision"],
        postgresql_where=sa.text("delivered_at IS NULL"),
    )


def _create_functions() -> None:
    statements = (
        r"""
        CREATE OR REPLACE FUNCTION vestry_record_financial_mutation(
            target_ledger_id uuid,
            source_family text,
            ledger_deleted boolean DEFAULT false
        )
        RETURNS void
        LANGUAGE plpgsql
        AS $function$
        DECLARE
            target_user_id text;
            transaction_identity text;
            event_id uuid;
            next_revision bigint;
        BEGIN
            IF target_ledger_id IS NULL THEN
                RETURN;
            END IF;
            SELECT owner_user_id
              INTO target_user_id
              FROM ledgers
             WHERE id = target_ledger_id;
            IF NULLIF(btrim(target_user_id), '') IS NULL THEN
                -- No Mission can exist for an unowned legacy Ledger. Assigning
                -- an owner is itself captured by the ledgers trigger.
                RETURN;
            END IF;

            transaction_identity := pg_current_xact_id()::text;
            SELECT id
              INTO event_id
              FROM mission_ledger_event_outbox
             WHERE ledger_id = target_ledger_id
               AND origin_xid = transaction_identity
             FOR UPDATE;
            IF event_id IS NOT NULL THEN
                UPDATE mission_ledger_event_outbox
                   SET payload = jsonb_set(
                       jsonb_set(
                           payload,
                           '{changed_sources}',
                           COALESCE(payload -> 'changed_sources', '{}'::jsonb)
                           || jsonb_build_object(
                               source_family,
                               jsonb_build_object('all_records', true)
                           ),
                           true
                       ),
                       '{ledger_deleted}',
                       to_jsonb(
                           COALESCE(
                               (payload ->> 'ledger_deleted')::boolean,
                               false
                           ) OR ledger_deleted
                       ),
                       true
                   )
                 WHERE id = event_id;
                RETURN;
            END IF;

            INSERT INTO ledger_mutation_frontiers (
                ledger_id,
                revision,
                updated_at
            ) VALUES (
                target_ledger_id,
                0,
                clock_timestamp()
            )
            ON CONFLICT (ledger_id) DO NOTHING;

            -- This row lock is the commit-order barrier. A later writer for
            -- the same Ledger cannot obtain a revision until this transaction
            -- commits or rolls back.
            UPDATE ledger_mutation_frontiers
               SET revision = revision + 1,
                   updated_at = clock_timestamp()
             WHERE ledger_id = target_ledger_id
             RETURNING revision INTO next_revision;
            IF next_revision IS NULL THEN
                RAISE EXCEPTION
                    'Ledger mutation frontier missing for %', target_ledger_id;
            END IF;

            INSERT INTO mission_ledger_event_outbox (
                id,
                user_id,
                ledger_id,
                frontier_revision,
                origin_xid,
                payload,
                occurred_at
            ) VALUES (
                gen_random_uuid(),
                target_user_id,
                target_ledger_id,
                next_revision,
                transaction_identity,
                jsonb_build_object(
                    'schema_version', 1,
                    'ledger_deleted', ledger_deleted,
                    'changed_sources', jsonb_build_object(
                        source_family,
                        jsonb_build_object('all_records', true)
                    )
                ),
                clock_timestamp()
            );
        END
        $function$;
        """,
        r"""
        CREATE OR REPLACE FUNCTION vestry_resolve_financial_mutation_ledger(
            resolver text,
            row_payload jsonb
        )
        RETURNS uuid
        LANGUAGE plpgsql
        STABLE
        AS $function$
        DECLARE
            resolved uuid;
            parent_id uuid;
        BEGIN
            IF row_payload IS NULL THEN
                RETURN NULL;
            END IF;
            IF resolver = 'ledger' THEN
                RETURN NULLIF(row_payload ->> 'id', '')::uuid;
            ELSIF resolver = 'direct' THEN
                RETURN NULLIF(row_payload ->> 'ledger_id', '')::uuid;
            ELSIF resolver = 'account' THEN
                parent_id := NULLIF(row_payload ->> 'account_id', '')::uuid;
                SELECT ledger_id INTO resolved FROM accounts WHERE id = parent_id;
                RETURN resolved;
            ELSIF resolver = 'statement' THEN
                parent_id := NULLIF(row_payload ->> 'statement_id', '')::uuid;
                SELECT ledger_id
                  INTO resolved
                  FROM credit_card_statements
                 WHERE id = parent_id;
                RETURN resolved;
            ELSIF resolver = 'subscription' THEN
                parent_id := NULLIF(row_payload ->> 'subscription_id', '')::uuid;
                SELECT ledger_id
                  INTO resolved
                  FROM subscriptions
                 WHERE id = parent_id;
                RETURN resolved;
            END IF;
            RAISE EXCEPTION 'Unsupported financial mutation resolver %', resolver;
        END
        $function$;
        """,
        r"""
        CREATE OR REPLACE FUNCTION vestry_capture_financial_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $function$
        DECLARE
            old_ledger_id uuid;
            new_ledger_id uuid;
            old_payload jsonb;
            new_payload jsonb;
            ledger_deleted boolean;
        BEGIN
            ledger_deleted := TG_TABLE_NAME = 'ledgers' AND TG_OP = 'DELETE';
            IF TG_OP <> 'INSERT' THEN
                old_payload := to_jsonb(OLD);
                old_ledger_id := vestry_resolve_financial_mutation_ledger(
                    TG_ARGV[0], old_payload
                );
            END IF;
            IF TG_OP <> 'DELETE' THEN
                new_payload := to_jsonb(NEW);
                new_ledger_id := vestry_resolve_financial_mutation_ledger(
                    TG_ARGV[0], new_payload
                );
            END IF;

            IF TG_TABLE_NAME = 'ledgers'
               AND TG_OP = 'UPDATE'
               AND NULLIF(btrim(old_payload ->> 'owner_user_id'), '') IS NOT NULL
               AND (new_payload ->> 'owner_user_id') IS DISTINCT FROM
                   (old_payload ->> 'owner_user_id') THEN
                RAISE EXCEPTION 'Ledger owner is immutable once assigned';
            END IF;

            IF TG_TABLE_NAME = 'ledgers'
               AND TG_OP = 'INSERT'
               AND EXISTS (
                   SELECT 1
                     FROM ledger_mutation_frontiers
                    WHERE ledger_id = new_ledger_id
               ) THEN
                RAISE EXCEPTION
                    'Ledger UUID % cannot be reused after deletion', new_ledger_id;
            END IF;

            IF old_ledger_id IS NOT NULL THEN
                PERFORM vestry_record_financial_mutation(
                    old_ledger_id, TG_ARGV[1], ledger_deleted
                );
            END IF;
            IF new_ledger_id IS NOT NULL
               AND new_ledger_id IS DISTINCT FROM old_ledger_id THEN
                PERFORM vestry_record_financial_mutation(
                    new_ledger_id, TG_ARGV[1], false
                );
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END
        $function$;
        """,
    )
    for statement in statements:
        op.execute(statement)


def _create_triggers() -> None:
    for table, family, resolver in FINANCIAL_MUTATION_TRIGGER_SPECS:
        if table == "ledgers":
            op.execute(
                "DROP TRIGGER IF EXISTS financial_mission_mutation_ledgers "
                "ON ledgers"
            )
            op.execute(
                f"""
                CREATE TRIGGER financial_mission_mutation_ledgers
                AFTER INSERT OR UPDATE ON ledgers
                FOR EACH ROW
                EXECUTE FUNCTION vestry_capture_financial_mutation(
                    '{resolver}', '{family}'
                )
                """
            )
            op.execute(
                "DROP TRIGGER IF EXISTS financial_mission_mutation_ledgers_delete "
                "ON ledgers"
            )
            op.execute(
                f"""
                CREATE TRIGGER financial_mission_mutation_ledgers_delete
                BEFORE DELETE ON ledgers
                FOR EACH ROW
                EXECUTE FUNCTION vestry_capture_financial_mutation(
                    '{resolver}', '{family}'
                )
                """
            )
            continue
        op.execute(
            f"DROP TRIGGER IF EXISTS financial_mission_mutation_{table} ON {table}"
        )
        op.execute(
            f"""
            CREATE TRIGGER financial_mission_mutation_{table}
            AFTER INSERT OR UPDATE OR DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION vestry_capture_financial_mutation(
                '{resolver}', '{family}'
            )
            """
        )


def _drop_prior_incarnation_artifacts() -> None:
    # An earlier incarnation of this revision materialized frozen Ledger copies
    # into ledger_snapshot_manifests. Databases that applied it keep the table
    # and an old trigger-function body with nothing reading them; converge by
    # dropping the artifact before installing the frontier-only functions.
    op.execute("DROP TABLE IF EXISTS ledger_snapshot_manifests CASCADE")


def upgrade() -> None:
    _drop_prior_incarnation_artifacts()
    _create_tables()
    _create_functions()
    _create_triggers()
    # Trigger DDL holds the source-table locks until this migration commits.
    # Backfilling after those locks are acquired closes the online-upgrade gap:
    # every owned Ledger visible here either gets revision zero below or was
    # created by a transaction that completed before its trigger was installed.
    op.execute(
        """
        INSERT INTO ledger_mutation_frontiers (ledger_id, revision)
        SELECT id, 0
          FROM ledgers
         WHERE owner_user_id IS NOT NULL
        ON CONFLICT (ledger_id) DO NOTHING
        """
    )
    _enable_owner_policy(
        "ledger_mutation_frontiers",
        "current_user_owns_ledger(ledger_id)",
    )
    # The outbox is keyed by user_id, not ledger ownership: its final deletion
    # event must stay readable by its owner after the ledger row is gone.
    _enable_owner_policy(
        "mission_ledger_event_outbox",
        "user_id = current_app_user_id()",
    )


def downgrade() -> None:
    for table, _family, _resolver in reversed(FINANCIAL_MUTATION_TRIGGER_SPECS):
        if table == "ledgers":
            op.execute(
                "DROP TRIGGER IF EXISTS financial_mission_mutation_ledgers_delete "
                "ON ledgers"
            )
            op.execute(
                "DROP TRIGGER IF EXISTS financial_mission_mutation_ledgers ON ledgers"
            )
            continue
        op.execute(
            f"DROP TRIGGER IF EXISTS financial_mission_mutation_{table} ON {table}"
        )
    op.execute("DROP FUNCTION IF EXISTS vestry_capture_financial_mutation()")
    op.execute(
        "DROP FUNCTION IF EXISTS vestry_resolve_financial_mutation_ledger(text, jsonb)"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS vestry_record_financial_mutation(uuid, text, boolean)"
    )
    op.execute(
        "DROP POLICY IF EXISTS ledger_mutation_frontiers_owner_all "
        "ON ledger_mutation_frontiers"
    )
    op.execute(
        "DROP POLICY IF EXISTS mission_ledger_event_outbox_owner_all "
        "ON mission_ledger_event_outbox"
    )
    op.drop_table("mission_ledger_event_outbox")
    op.drop_table("ledger_mutation_frontiers")
    _drop_prior_incarnation_artifacts()
