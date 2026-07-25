"""Add durable provider attempts and a canonical Credit accounting boundary.

Revision ID: 20260723_0067
Revises: 20260723_0066
Create Date: 2026-07-23
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260723_0067"
down_revision = "20260723_0066"
branch_labels = None
depends_on = None


def _create_database_roles() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_roles WHERE rolname = 'vestry_credit_runtime'
            ) THEN
                CREATE ROLE vestry_credit_runtime
                    NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
                    NOINHERIT NOBYPASSRLS;
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_roles WHERE rolname = 'vestry_credit_admin'
            ) THEN
                CREATE ROLE vestry_credit_admin
                    NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
                    NOINHERIT NOBYPASSRLS;
            END IF;
            EXECUTE format(
                'GRANT vestry_credit_runtime, vestry_credit_admin TO %I',
                current_user
            );
        END
        $$;
        """
    )
    op.execute(
        """
        DO $$
        DECLARE
            target_schema text := current_schema();
        BEGIN
            EXECUTE format(
                'GRANT USAGE ON SCHEMA %I TO '
                'vestry_credit_runtime, vestry_credit_admin',
                target_schema
            );
        END
        $$;
        """
    )


def _install_role_grants_and_policies() -> None:
    op.execute(
        """
        REVOKE ALL ON
            ai_usage_events,
            credit_cost_receipts,
            provider_usage_attempts,
            provider_billing_statements,
            provider_billing_statement_lines
        FROM PUBLIC
        """
    )
    op.execute(
        """
        GRANT SELECT, INSERT, UPDATE ON ai_usage_events
        TO vestry_credit_runtime
        """
    )
    op.execute(
        """
        GRANT SELECT, INSERT ON credit_cost_receipts
        TO vestry_credit_runtime
        """
    )
    op.execute(
        """
        GRANT SELECT, INSERT, UPDATE ON provider_usage_attempts
        TO vestry_credit_runtime
        """
    )
    op.execute(
        """
        GRANT SELECT ON
            ai_usage_events,
            credit_cost_receipts,
            provider_usage_attempts
        TO vestry_credit_admin
        """
    )
    op.execute(
        """
        GRANT SELECT, INSERT, UPDATE ON
            provider_billing_statements,
            provider_billing_statement_lines
        TO vestry_credit_admin
        """
    )
    op.execute(
        """
        GRANT EXECUTE ON FUNCTION current_app_user_id()
        TO vestry_credit_runtime, vestry_credit_admin
        """
    )

    op.execute(
        "DROP POLICY IF EXISTS ai_usage_events_platform_accounting ON ai_usage_events"
    )
    op.execute(
        """
        CREATE POLICY ai_usage_events_platform_insert
        ON ai_usage_events
        FOR INSERT
        TO vestry_credit_runtime
        WITH CHECK (user_id IS NULL)
        """
    )
    op.execute(
        """
        CREATE POLICY ai_usage_events_platform_update
        ON ai_usage_events
        FOR UPDATE
        TO vestry_credit_runtime
        USING (user_id IS NULL)
        WITH CHECK (user_id IS NULL)
        """
    )
    op.execute(
        """
        CREATE POLICY ai_usage_events_admin_select
        ON ai_usage_events
        FOR SELECT
        TO vestry_credit_admin
        USING (true)
        """
    )

    op.execute(
        "DROP POLICY IF EXISTS credit_cost_receipts_owner_insert "
        "ON credit_cost_receipts"
    )
    op.execute(
        """
        CREATE POLICY credit_cost_receipts_runtime_insert
        ON credit_cost_receipts
        FOR INSERT
        TO vestry_credit_runtime
        WITH CHECK (
            user_id = current_app_user_id()
            OR user_id IS NULL
        )
        """
    )
    op.execute(
        """
        CREATE POLICY credit_cost_receipts_runtime_select
        ON credit_cost_receipts
        FOR SELECT
        TO vestry_credit_runtime
        USING (
            user_id = current_app_user_id()
            OR user_id IS NULL
        )
        """
    )
    op.execute(
        """
        CREATE POLICY credit_cost_receipts_admin_select
        ON credit_cost_receipts
        FOR SELECT
        TO vestry_credit_admin
        USING (true)
        """
    )

    op.execute(
        """
        CREATE POLICY provider_usage_attempts_runtime_all
        ON provider_usage_attempts
        FOR ALL
        TO vestry_credit_runtime
        USING (
            user_id = current_app_user_id()
            OR user_id IS NULL
        )
        WITH CHECK (
            user_id = current_app_user_id()
            OR user_id IS NULL
        )
        """
    )
    op.execute(
        """
        CREATE POLICY provider_usage_attempts_admin_select
        ON provider_usage_attempts
        FOR SELECT
        TO vestry_credit_admin
        USING (true)
        """
    )
    op.execute(
        """
        CREATE POLICY provider_billing_statements_admin_all
        ON provider_billing_statements
        FOR ALL
        TO vestry_credit_admin
        USING (true)
        WITH CHECK (true)
        """
    )
    op.execute(
        """
        CREATE POLICY provider_billing_statement_lines_admin_all
        ON provider_billing_statement_lines
        FOR ALL
        TO vestry_credit_admin
        USING (true)
        WITH CHECK (true)
        """
    )

    for table_name in (
        "ai_usage_events",
        "credit_cost_receipts",
        "provider_usage_attempts",
        "provider_billing_statements",
        "provider_billing_statement_lines",
    ):
        op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    _create_database_roles()

    op.add_column(
        "ai_usage_events",
        sa.Column(
            "provider_account_id",
            sa.String(length=128),
            nullable=False,
            server_default="legacy-default",
        ),
    )
    op.execute(
        """
        UPDATE ai_usage_events
        SET provider_account_id = CASE provider
            WHEN 'glm' THEN 'glm-platform-default'
            WHEN 'voyage' THEN 'voyage-platform-default'
            ELSE provider || '-analytics'
        END
        WHERE provider_account_id = 'legacy-default'
        """
    )
    op.add_column(
        "ai_usage_events",
        sa.Column(
            "provider_occurred_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.execute(
        "UPDATE ai_usage_events "
        "SET provider_occurred_at = created_at "
        "WHERE provider_occurred_at IS NULL"
    )
    op.alter_column("ai_usage_events", "provider_occurred_at", nullable=False)
    op.drop_index("uq_ai_usage_provider_request", table_name="ai_usage_events")
    op.create_index(
        "uq_ai_usage_provider_request",
        "ai_usage_events",
        ["provider", "provider_account_id", "provider_request_id"],
        unique=True,
        postgresql_where=sa.text("provider_request_id IS NOT NULL"),
    )

    op.create_table(
        "provider_usage_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("provider_account_id", sa.String(length=128), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("usage_kind", sa.String(length=16), nullable=False),
        sa.Column("input_type", sa.String(length=16), nullable=True),
        sa.Column("user_id", sa.String(length=128), nullable=True),
        sa.Column("billing_scope", sa.String(length=16), nullable=False),
        sa.Column("payer_scope", sa.String(length=16), nullable=False),
        sa.Column("credential_source", sa.String(length=16), nullable=False),
        sa.Column("scenario", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=128), nullable=True),
        sa.Column("session_id", sa.String(length=128), nullable=True),
        sa.Column("provider_pricing_version", sa.String(length=64), nullable=False),
        sa.Column("credit_pricing_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("provider_request_id", sa.String(length=256), nullable=True),
        sa.Column(
            "request_started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("provider_occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "finalized_receipt_id",
            postgresql.UUID(as_uuid=False),
            nullable=True,
        ),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column("last_error_message", sa.String(length=512), nullable=True),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "provider IN ('glm', 'voyage')",
            name="ck_provider_attempt_provider",
        ),
        sa.CheckConstraint(
            "usage_kind IN ('inference', 'embedding')",
            name="ck_provider_attempt_usage_kind",
        ),
        sa.CheckConstraint(
            "(usage_kind = 'embedding' AND input_type IN ('query', 'document')) "
            "OR (usage_kind = 'inference' AND input_type IS NULL)",
            name="ck_provider_attempt_input_type",
        ),
        sa.CheckConstraint(
            "billing_scope IN ('user', 'platform')",
            name="ck_provider_attempt_billing_scope",
        ),
        sa.CheckConstraint(
            "(billing_scope = 'user' AND user_id IS NOT NULL) "
            "OR (billing_scope = 'platform' AND user_id IS NULL)",
            name="ck_provider_attempt_owner",
        ),
        sa.CheckConstraint(
            "payer_scope = 'platform'",
            name="ck_provider_attempt_payer",
        ),
        sa.CheckConstraint(
            "credential_source = 'platform'",
            name="ck_provider_attempt_credential",
        ),
        sa.CheckConstraint(
            "status IN ('started', 'uncertain', 'finalized', 'deduplicated')",
            name="ck_provider_attempt_status",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_provider_attempt_status_started",
        "provider_usage_attempts",
        ["status", "request_started_at"],
    )
    op.create_index(
        "ix_provider_attempt_provider_request",
        "provider_usage_attempts",
        ["provider", "provider_account_id", "provider_request_id"],
        postgresql_where=sa.text("provider_request_id IS NOT NULL"),
    )
    op.create_index(
        "ix_provider_attempt_user_started",
        "provider_usage_attempts",
        ["user_id", "request_started_at"],
    )
    op.execute("ALTER TABLE provider_usage_attempts ENABLE ROW LEVEL SECURITY")

    op.add_column(
        "credit_cost_receipts",
        sa.Column(
            "provider_account_id",
            sa.String(length=128),
            nullable=False,
            server_default="legacy-default",
        ),
    )
    op.add_column(
        "credit_cost_receipts",
        sa.Column(
            "provider_occurred_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.execute(
        """
        UPDATE credit_cost_receipts AS receipt
        SET provider_account_id = usage.provider_account_id
        FROM ai_usage_events AS usage
        WHERE usage.id = receipt.ai_usage_event_id
          AND receipt.provider_account_id = 'legacy-default'
        """
    )
    op.add_column(
        "credit_cost_receipts",
        sa.Column(
            "payer_scope",
            sa.String(length=16),
            nullable=False,
            server_default="platform",
        ),
    )
    op.add_column(
        "credit_cost_receipts",
        sa.Column(
            "credential_source",
            sa.String(length=16),
            nullable=False,
            server_default="platform",
        ),
    )
    op.add_column(
        "credit_cost_receipts",
        sa.Column(
            "attempt_id",
            postgresql.UUID(as_uuid=False),
            nullable=True,
        ),
    )
    op.execute(
        "UPDATE credit_cost_receipts "
        "SET provider_occurred_at = created_at "
        "WHERE provider_occurred_at IS NULL"
    )
    op.alter_column("credit_cost_receipts", "provider_occurred_at", nullable=False)
    op.create_check_constraint(
        "ck_credit_receipt_payer",
        "credit_cost_receipts",
        "payer_scope = 'platform'",
    )
    op.create_check_constraint(
        "ck_credit_receipt_credential",
        "credit_cost_receipts",
        "credential_source = 'platform'",
    )
    op.drop_constraint(
        "uq_credit_receipt_provider_request",
        "credit_cost_receipts",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_credit_receipt_provider_account_request",
        "credit_cost_receipts",
        ["provider", "provider_account_id", "provider_request_id"],
    )
    op.create_unique_constraint(
        "uq_credit_receipt_attempt",
        "credit_cost_receipts",
        ["attempt_id"],
    )
    op.create_foreign_key(
        "fk_credit_receipt_attempt",
        "credit_cost_receipts",
        "provider_usage_attempts",
        ["attempt_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_provider_attempt_finalized_receipt",
        "provider_usage_attempts",
        "credit_cost_receipts",
        ["finalized_receipt_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_credit_receipts_account_occurred",
        "credit_cost_receipts",
        ["provider", "provider_account_id", "provider_occurred_at"],
    )

    op.alter_column(
        "provider_billing_statements",
        "source_reference",
        new_column_name="external_statement_id",
        existing_type=sa.String(length=256),
        existing_nullable=False,
    )
    op.add_column(
        "provider_billing_statements",
        sa.Column(
            "provider_account_id",
            sa.String(length=128),
            nullable=False,
            server_default="legacy-default",
        ),
    )
    op.execute(
        """
        UPDATE provider_billing_statements
        SET provider_account_id = CASE provider
            WHEN 'glm' THEN 'glm-platform-default'
            WHEN 'voyage' THEN 'voyage-platform-default'
            ELSE 'legacy-default'
        END
        WHERE provider_account_id = 'legacy-default'
        """
    )
    op.add_column(
        "provider_billing_statements",
        sa.Column(
            "billing_timezone",
            sa.String(length=64),
            nullable=False,
            server_default="UTC",
        ),
    )
    op.add_column(
        "provider_billing_statements",
        sa.Column(
            "statement_kind",
            sa.String(length=24),
            nullable=False,
            server_default="invoice",
        ),
    )
    op.add_column(
        "provider_billing_statements",
        sa.Column(
            "revision",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
    )
    op.add_column(
        "provider_billing_statements",
        sa.Column("source_digest", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "provider_billing_statements",
        sa.Column(
            "status",
            sa.String(length=24),
            nullable=False,
            server_default="active",
        ),
    )
    op.add_column(
        "provider_billing_statements",
        sa.Column(
            "supersedes_statement_id",
            postgresql.UUID(as_uuid=False),
            nullable=True,
        ),
    )
    op.add_column(
        "provider_billing_statements",
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "UPDATE provider_billing_statements "
        "SET source_digest = payload_hash "
        "WHERE source_digest IS NULL"
    )
    op.alter_column("provider_billing_statements", "source_digest", nullable=False)
    op.drop_constraint(
        "uq_provider_statement_reference",
        "provider_billing_statements",
        type_="unique",
    )
    op.create_check_constraint(
        "ck_provider_statement_kind",
        "provider_billing_statements",
        "statement_kind = 'invoice'",
    )
    op.create_check_constraint(
        "ck_provider_statement_revision",
        "provider_billing_statements",
        "revision >= 1",
    )
    op.create_check_constraint(
        "ck_provider_statement_status",
        "provider_billing_statements",
        "status IN ('active', 'superseded')",
    )
    op.create_check_constraint(
        "ck_provider_statement_supersession",
        "provider_billing_statements",
        "(status = 'active' AND superseded_at IS NULL) "
        "OR (status = 'superseded' AND superseded_at IS NOT NULL)",
    )
    op.create_unique_constraint(
        "uq_provider_statement_external_revision",
        "provider_billing_statements",
        [
            "provider",
            "provider_account_id",
            "external_statement_id",
            "revision",
        ],
    )
    op.create_index(
        "uq_provider_statement_source_digest",
        "provider_billing_statements",
        ["provider", "provider_account_id", "source_digest"],
        unique=True,
    )
    op.create_index(
        "uq_provider_statement_active_external",
        "provider_billing_statements",
        ["provider", "provider_account_id", "external_statement_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "uq_provider_statement_active_period",
        "provider_billing_statements",
        [
            "provider",
            "provider_account_id",
            "statement_kind",
            "period_start",
            "period_end",
        ],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_foreign_key(
        "fk_provider_statement_supersedes",
        "provider_billing_statements",
        "provider_billing_statements",
        ["supersedes_statement_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.create_table(
        "provider_billing_statement_lines",
        sa.Column("id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column(
            "statement_id",
            postgresql.UUID(as_uuid=False),
            nullable=False,
        ),
        sa.Column("external_line_id", sa.String(length=256), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("usage_kind", sa.String(length=16), nullable=True),
        sa.Column("input_type", sa.String(length=16), nullable=True),
        sa.Column("gross_cost_usd_ticks", sa.BigInteger(), nullable=False),
        sa.Column("provider_credit_usd_ticks", sa.BigInteger(), nullable=False),
        sa.Column("net_cost_usd_ticks", sa.BigInteger(), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "gross_cost_usd_ticks >= 0 "
            "AND provider_credit_usd_ticks >= 0 "
            "AND net_cost_usd_ticks >= 0",
            name="ck_provider_statement_line_costs",
        ),
        sa.CheckConstraint(
            "provider_credit_usd_ticks <= gross_cost_usd_ticks",
            name="ck_provider_statement_line_credit_cap",
        ),
        sa.CheckConstraint(
            "ABS((gross_cost_usd_ticks - provider_credit_usd_ticks) "
            "- net_cost_usd_ticks) <= 1000000",
            name="ck_provider_statement_line_net",
        ),
        sa.CheckConstraint(
            "(usage_kind IS NULL AND input_type IS NULL) "
            "OR (usage_kind = 'inference' AND input_type IS NULL) "
            "OR (usage_kind = 'embedding' "
            "AND input_type IN ('query', 'document'))",
            name="ck_provider_statement_line_usage",
        ),
        sa.ForeignKeyConstraint(
            ["statement_id"],
            ["provider_billing_statements.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "statement_id",
            "external_line_id",
            name="uq_provider_statement_line_external",
        ),
    )
    op.execute(
        """
        INSERT INTO provider_billing_statement_lines (
            id,
            statement_id,
            external_line_id,
            gross_cost_usd_ticks,
            provider_credit_usd_ticks,
            net_cost_usd_ticks,
            metadata
        )
        SELECT
            gen_random_uuid(),
            id,
            'legacy-summary',
            gross_cost_usd_ticks,
            provider_credit_usd_ticks,
            net_cost_usd_ticks,
            jsonb_build_object('migrated_summary', true)
        FROM provider_billing_statements
        """
    )
    op.create_index(
        "ix_provider_statement_lines_statement",
        "provider_billing_statement_lines",
        ["statement_id"],
    )

    _install_role_grants_and_policies()


def downgrade() -> None:
    for policy_name, table_name in (
        ("ai_usage_events_platform_insert", "ai_usage_events"),
        ("ai_usage_events_platform_update", "ai_usage_events"),
        ("ai_usage_events_admin_select", "ai_usage_events"),
        ("credit_cost_receipts_runtime_insert", "credit_cost_receipts"),
        ("credit_cost_receipts_runtime_select", "credit_cost_receipts"),
        ("credit_cost_receipts_admin_select", "credit_cost_receipts"),
        ("provider_usage_attempts_runtime_all", "provider_usage_attempts"),
        ("provider_usage_attempts_admin_select", "provider_usage_attempts"),
        (
            "provider_billing_statements_admin_all",
            "provider_billing_statements",
        ),
        (
            "provider_billing_statement_lines_admin_all",
            "provider_billing_statement_lines",
        ),
    ):
        op.execute(f"DROP POLICY IF EXISTS {policy_name} ON {table_name}")

    for table_name in (
        "provider_billing_statement_lines",
        "provider_billing_statements",
        "provider_usage_attempts",
        "credit_cost_receipts",
        "ai_usage_events",
    ):
        op.execute(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY")

    op.drop_table("provider_billing_statement_lines")
    op.drop_constraint(
        "fk_provider_statement_supersedes",
        "provider_billing_statements",
        type_="foreignkey",
    )
    op.drop_index(
        "uq_provider_statement_active_period",
        table_name="provider_billing_statements",
    )
    op.drop_index(
        "uq_provider_statement_active_external",
        table_name="provider_billing_statements",
    )
    op.drop_index(
        "uq_provider_statement_source_digest",
        table_name="provider_billing_statements",
    )
    op.drop_constraint(
        "uq_provider_statement_external_revision",
        "provider_billing_statements",
        type_="unique",
    )
    for constraint_name in (
        "ck_provider_statement_supersession",
        "ck_provider_statement_status",
        "ck_provider_statement_revision",
        "ck_provider_statement_kind",
    ):
        op.drop_constraint(
            constraint_name,
            "provider_billing_statements",
            type_="check",
        )
    for column_name in (
        "superseded_at",
        "supersedes_statement_id",
        "status",
        "source_digest",
        "revision",
        "statement_kind",
        "billing_timezone",
        "provider_account_id",
    ):
        op.drop_column("provider_billing_statements", column_name)
    op.alter_column(
        "provider_billing_statements",
        "external_statement_id",
        new_column_name="source_reference",
        existing_type=sa.String(length=256),
        existing_nullable=False,
    )
    op.create_unique_constraint(
        "uq_provider_statement_reference",
        "provider_billing_statements",
        ["provider", "source_reference"],
    )

    op.drop_constraint(
        "fk_provider_attempt_finalized_receipt",
        "provider_usage_attempts",
        type_="foreignkey",
    )
    op.drop_index(
        "ix_credit_receipts_account_occurred",
        table_name="credit_cost_receipts",
    )
    op.drop_constraint(
        "fk_credit_receipt_attempt",
        "credit_cost_receipts",
        type_="foreignkey",
    )
    op.drop_constraint(
        "uq_credit_receipt_attempt",
        "credit_cost_receipts",
        type_="unique",
    )
    op.drop_constraint(
        "uq_credit_receipt_provider_account_request",
        "credit_cost_receipts",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_credit_receipt_provider_request",
        "credit_cost_receipts",
        ["provider", "provider_request_id"],
    )
    op.drop_constraint(
        "ck_credit_receipt_credential",
        "credit_cost_receipts",
        type_="check",
    )
    op.drop_constraint(
        "ck_credit_receipt_payer",
        "credit_cost_receipts",
        type_="check",
    )
    for column_name in (
        "attempt_id",
        "credential_source",
        "payer_scope",
        "provider_occurred_at",
        "provider_account_id",
    ):
        op.drop_column("credit_cost_receipts", column_name)

    op.drop_table("provider_usage_attempts")

    op.drop_index("uq_ai_usage_provider_request", table_name="ai_usage_events")
    op.create_index(
        "uq_ai_usage_provider_request",
        "ai_usage_events",
        ["provider", "provider_request_id"],
        unique=True,
        postgresql_where=sa.text("provider_request_id IS NOT NULL"),
    )
    op.drop_column("ai_usage_events", "provider_occurred_at")
    op.drop_column("ai_usage_events", "provider_account_id")

    op.execute(
        """
        CREATE POLICY ai_usage_events_platform_accounting
        ON ai_usage_events
        FOR ALL
        USING (user_id IS NULL AND current_app_user_id() IS NULL)
        WITH CHECK (user_id IS NULL AND current_app_user_id() IS NULL)
        """
    )
    op.execute(
        """
        CREATE POLICY credit_cost_receipts_owner_insert
        ON credit_cost_receipts
        FOR INSERT
        WITH CHECK (
            user_id = current_app_user_id()
            OR (user_id IS NULL AND current_app_user_id() IS NULL)
        )
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            EXECUTE format(
                'REVOKE vestry_credit_runtime, vestry_credit_admin FROM %I',
                current_user
            );
        END
        $$;
        """
    )
    op.execute("DROP OWNED BY vestry_credit_runtime")
    op.execute("DROP OWNED BY vestry_credit_admin")
    op.execute("DROP ROLE IF EXISTS vestry_credit_runtime")
    op.execute("DROP ROLE IF EXISTS vestry_credit_admin")
