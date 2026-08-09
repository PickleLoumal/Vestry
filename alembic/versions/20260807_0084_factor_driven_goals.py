"""Replace legacy Goal fields with the factor-driven Goal contract.

Revision ID: 20260807_0084
Revises: 20260805_0083
Create Date: 2026-08-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260807_0084"
down_revision: str | None = "20260805_0083"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

def _enable_all_policy(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {table}_owner_all ON {table}")
    op.execute(
        f"""
        CREATE POLICY {table}_owner_all ON {table} FOR ALL
        USING (current_user_owns_ledger(ledger_id))
        WITH CHECK (current_user_owns_ledger(ledger_id))
        """
    )


def _create_domain_tables() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    now = sa.text("now()")

    # Goal account ownership FKs must be valid at this revision. 0084 cannot
    # depend on a uniqueness constraint introduced by a later migration.
    op.create_unique_constraint(
        "uq_accounts_ledger_id_id",
        "accounts",
        ["ledger_id", "id"],
    )
    op.create_unique_constraint(
        "uq_goals_id_ledger_id",
        "goals",
        ["id", "ledger_id"],
    )

    op.create_table(
        "goal_definition_revisions",
        sa.Column("id", uuid, nullable=False),
        sa.Column("goal_id", uuid, nullable=False),
        sa.Column("ledger_id", uuid, nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=True),
        sa.Column("importance", sa.String(32), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column(
            "metadata", jsonb, server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=now,
            nullable=False,
        ),
        sa.CheckConstraint(
            "importance IN ('essential', 'standard', 'aspirational')",
            name="ck_goal_definition_revisions_importance_valid",
        ),
        sa.CheckConstraint(
            "revision_number > 0",
            name="ck_goal_definition_revisions_number_positive",
        ),
        sa.ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_definition_revisions_goal_ledger",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "id",
            "goal_id",
            name="uq_goal_definition_revisions_id_goal_id",
        ),
        sa.UniqueConstraint(
            "id",
            "ledger_id",
            name="uq_goal_definition_revisions_id_ledger_id",
        ),
        sa.UniqueConstraint(
            "goal_id",
            "revision_number",
            name="uq_goal_definition_revisions_goal_number",
        ),
    )
    op.create_index(
        "ix_goal_definition_revisions_goal_effective",
        "goal_definition_revisions",
        ["goal_id", "effective_from"],
    )
    op.create_index(
        "ix_goal_definition_revisions_ledger_id",
        "goal_definition_revisions",
        ["ledger_id"],
    )

    op.create_table(
        "goal_lifecycle_events",
        sa.Column("id", uuid, nullable=False),
        sa.Column("goal_id", uuid, nullable=False),
        sa.Column("ledger_id", uuid, nullable=False),
        sa.Column("from_state", sa.String(32), nullable=True),
        sa.Column("to_state", sa.String(32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=now,
            nullable=False,
        ),
        sa.CheckConstraint(
            "from_state IS NULL OR from_state IN ('draft', 'active', 'paused', 'archived')",
            name="ck_goal_lifecycle_events_from_state_valid",
        ),
        sa.CheckConstraint(
            "to_state IN ('draft', 'active', 'paused', 'archived')",
            name="ck_goal_lifecycle_events_to_state_valid",
        ),
        sa.ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_lifecycle_events_goal_ledger",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_goal_lifecycle_events_goal_occurred",
        "goal_lifecycle_events",
        ["goal_id", "occurred_at"],
    )
    op.create_index(
        "ix_goal_lifecycle_events_ledger_id", "goal_lifecycle_events", ["ledger_id"]
    )

    op.create_table(
        "goal_factor_rules",
        sa.Column("id", uuid, nullable=False),
        sa.Column("definition_revision_id", uuid, nullable=False),
        sa.Column("ledger_id", uuid, nullable=False),
        sa.Column("metric_key", sa.String(64), nullable=False),
        sa.Column("identity_key", sa.String(160), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("unit", sa.String(32), nullable=False),
        sa.Column(
            "scope", jsonb, server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column(
            "window", jsonb, server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("presentation_role", sa.String(32), nullable=False),
        sa.Column("health_effect", sa.String(32), nullable=False),
        sa.Column("direction", sa.String(32), nullable=False),
        sa.Column("healthy_boundary", sa.Numeric(24, 6), nullable=False),
        sa.Column("critical_boundary", sa.Numeric(24, 6), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=now, nullable=False
        ),
        sa.CheckConstraint(
            "presentation_role IN ('primary', 'supporting')",
            name="ck_goal_factor_rules_presentation_role_valid",
        ),
        sa.CheckConstraint(
            "health_effect IN ('required', 'informational')",
            name="ck_goal_factor_rules_health_effect_valid",
        ),
        sa.CheckConstraint(
            "direction IN ('at_least', 'at_most')",
            name="ck_goal_factor_rules_direction_valid",
        ),
        sa.CheckConstraint(
            "metric_key IN ("
            "'net_worth', 'liquid_assets', 'monthly_income', "
            "'monthly_expense', 'monthly_net_cash_flow', "
            "'savings_rate_percent', 'liquidity_coverage_months', "
            "'survival_runway_months')",
            name="ck_goal_factor_rules_metric_catalog_valid",
        ),
        sa.CheckConstraint(
            "scope = '{\"type\":\"ledger\"}'::jsonb",
            name="ck_goal_factor_rules_scope_canonical",
        ),
        sa.CheckConstraint(
            "direction = CASE WHEN metric_key = 'monthly_expense' "
            "THEN 'at_most' ELSE 'at_least' END",
            name="ck_goal_factor_rules_catalog_direction",
        ),
        sa.CheckConstraint(
            "(direction = 'at_least' AND critical_boundary < healthy_boundary) "
            "OR (direction = 'at_most' AND critical_boundary > healthy_boundary)",
            name="ck_goal_factor_rules_boundaries_ordered",
        ),
        sa.CheckConstraint(
            "position >= 0",
            name="ck_goal_factor_rules_position_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["definition_revision_id", "ledger_id"],
            ["goal_definition_revisions.id", "goal_definition_revisions.ledger_id"],
            name="fk_goal_factor_rules_revision_ledger",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "definition_revision_id",
            "position",
            name="uq_goal_factor_rules_revision_position",
        ),
        sa.UniqueConstraint(
            "definition_revision_id",
            "identity_key",
            name="uq_goal_factor_rules_revision_identity",
        ),
    )
    op.create_index(
        "ix_goal_factor_rules_definition_revision_id",
        "goal_factor_rules",
        ["definition_revision_id"],
    )
    op.create_index(
        "ix_goal_factor_rules_metric_key", "goal_factor_rules", ["metric_key"]
    )
    op.create_index(
        "ix_goal_factor_rules_ledger_id", "goal_factor_rules", ["ledger_id"]
    )
    op.create_index(
        "ux_goal_factor_rules_revision_primary",
        "goal_factor_rules",
        ["definition_revision_id"],
        unique=True,
        postgresql_where=sa.text("enabled = true AND presentation_role = 'primary'"),
    )
    op.execute(
        """
        CREATE FUNCTION validate_goal_factor_registry_contract()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            reporting_currency text;
            expected_label text;
            expected_unit text;
            expected_direction text;
            window_kind text;
            window_months numeric;
            expected_identity text;
        BEGIN
            SELECT upper(ledger.reporting_currency)
            INTO reporting_currency
            FROM ledgers AS ledger
            WHERE ledger.id = NEW.ledger_id;
            IF reporting_currency IS NULL THEN
                RAISE EXCEPTION 'Goal factor ledger % does not exist', NEW.ledger_id;
            END IF;

            expected_label := CASE NEW.metric_key
                WHEN 'net_worth' THEN 'Net worth'
                WHEN 'liquid_assets' THEN 'Liquid assets'
                WHEN 'monthly_income' THEN 'Monthly income'
                WHEN 'monthly_expense' THEN 'Monthly expense'
                WHEN 'monthly_net_cash_flow' THEN 'Monthly net cash flow'
                WHEN 'savings_rate_percent' THEN 'Savings rate'
                WHEN 'liquidity_coverage_months' THEN 'Liquidity coverage'
                WHEN 'survival_runway_months' THEN 'Survival runway'
            END;
            IF expected_label IS NULL THEN
                RAISE EXCEPTION 'Unknown Goal factor metric %', NEW.metric_key;
            END IF;
            expected_unit := CASE
                WHEN NEW.metric_key = 'savings_rate_percent' THEN 'percent'
                WHEN NEW.metric_key IN (
                    'liquidity_coverage_months', 'survival_runway_months'
                ) THEN 'months'
                ELSE reporting_currency
            END;
            expected_direction := CASE
                WHEN NEW.metric_key = 'monthly_expense' THEN 'at_most'
                ELSE 'at_least'
            END;
            IF NEW.label <> expected_label
               OR NEW.unit <> expected_unit
               OR NEW.direction <> expected_direction THEN
                RAISE EXCEPTION
                    'Goal factor % registry identity does not match its catalog',
                    NEW.metric_key;
            END IF;
            IF NEW.scope <> '{"type":"ledger"}'::jsonb THEN
                RAISE EXCEPTION 'Goal factors support only the canonical ledger scope';
            END IF;
            IF jsonb_typeof(NEW.window) IS DISTINCT FROM 'object' THEN
                RAISE EXCEPTION 'Goal factor window must be an object';
            END IF;
            window_kind := NEW.window->>'kind';
            IF window_kind = 'trailing_months' THEN
                IF (NEW.window - ARRAY['kind', 'months']) <> '{}'::jsonb
                   OR jsonb_typeof(NEW.window->'months') IS DISTINCT FROM 'number' THEN
                    RAISE EXCEPTION
                        'trailing_months requires only an integer months value';
                END IF;
                window_months := (NEW.window->>'months')::numeric;
                IF window_months < 1
                   OR window_months > 24
                   OR window_months <> trunc(window_months) THEN
                    RAISE EXCEPTION
                        'trailing_months requires months between 1 and 24';
                END IF;
            ELSIF window_kind IN ('current_position', 'calendar_month') THEN
                IF NEW.window <> jsonb_build_object('kind', window_kind) THEN
                    RAISE EXCEPTION
                        'Goal factor window contains non-canonical fields';
                END IF;
            ELSE
                RAISE EXCEPTION 'Unsupported Goal factor window %', window_kind;
            END IF;
            IF (
                NEW.metric_key IN ('net_worth', 'liquid_assets')
                AND window_kind <> 'current_position'
            ) OR (
                NEW.metric_key IN (
                    'monthly_income',
                    'monthly_expense',
                    'monthly_net_cash_flow',
                    'savings_rate_percent'
                )
                AND window_kind NOT IN ('calendar_month', 'trailing_months')
            ) OR (
                NEW.metric_key IN (
                    'liquidity_coverage_months', 'survival_runway_months'
                )
                AND window_kind <> 'trailing_months'
            ) THEN
                RAISE EXCEPTION
                    'Goal factor % does not support window %',
                    NEW.metric_key,
                    window_kind;
            END IF;
            expected_identity := concat_ws(
                ':',
                NEW.metric_key,
                'ledger',
                window_kind,
                CASE
                    WHEN window_kind = 'trailing_months'
                    THEN window_months::integer::text
                    ELSE '-'
                END
            );
            IF NEW.identity_key <> expected_identity THEN
                RAISE EXCEPTION
                    'Goal factor identity_key does not match its registry identity';
            END IF;
            RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER goal_factor_rules_registry_contract
        BEFORE INSERT OR UPDATE ON goal_factor_rules
        FOR EACH ROW EXECUTE FUNCTION validate_goal_factor_registry_contract()
        """
    )

    op.create_table(
        "goal_funding_rules",
        sa.Column("definition_revision_id", uuid, nullable=False),
        sa.Column("ledger_id", uuid, nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("target_amount", sa.Numeric(24, 4), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=now, nullable=False
        ),
        sa.CheckConstraint(
            "target_amount IS NULL OR target_amount > 0",
            name="ck_goal_funding_rules_target_positive",
        ),
        sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_goal_funding_rules_currency_valid",
        ),
        sa.ForeignKeyConstraint(
            ["definition_revision_id", "ledger_id"],
            ["goal_definition_revisions.id", "goal_definition_revisions.ledger_id"],
            name="fk_goal_funding_rules_revision_ledger",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("definition_revision_id"),
    )
    op.create_index(
        "ix_goal_funding_rules_ledger_id", "goal_funding_rules", ["ledger_id"]
    )

    op.create_table(
        "goal_funding_binding_events",
        sa.Column("id", uuid, nullable=False),
        sa.Column("goal_id", uuid, nullable=False),
        sa.Column("ledger_id", uuid, nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("previous_binding", jsonb, nullable=True),
        sa.Column("current_binding", jsonb, nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=now,
            nullable=False,
        ),
        sa.CheckConstraint(
            "event_type IN ('bound', 'unbound', 'rebound', 'archived')",
            name="ck_goal_funding_binding_events_type_valid",
        ),
        sa.CheckConstraint(
            "revision_number > 0",
            name="ck_goal_funding_binding_events_revision_positive",
        ),
        sa.ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_funding_binding_events_goal_ledger",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "goal_id",
            "revision_number",
            name="uq_goal_funding_binding_events_goal_revision",
        ),
    )
    op.create_index(
        "ix_goal_funding_binding_events_goal_occurred",
        "goal_funding_binding_events",
        ["goal_id", "occurred_at"],
    )
    op.create_index(
        "ix_goal_funding_binding_events_ledger_id",
        "goal_funding_binding_events",
        ["ledger_id"],
    )

    op.create_table(
        "goal_command_receipts",
        sa.Column("id", uuid, nullable=False),
        sa.Column("ledger_id", uuid, nullable=False),
        sa.Column("idempotency_key", sa.String(255), nullable=False),
        sa.Column("command_kind", sa.String(64), nullable=False),
        sa.Column("payload_fingerprint", sa.String(64), nullable=False),
        sa.Column("goal_id", uuid, nullable=True),
        sa.Column("result", jsonb, nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=now, nullable=False
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "command_kind IN ('create', 'definition_revision', "
            "'lifecycle_transition', 'funding_bind', 'funding_rebind', "
            "'funding_unbind', 'funded_archive')",
            name="ck_goal_command_receipts_kind_valid",
        ),
        sa.CheckConstraint(
            "(goal_id IS NULL AND result IS NULL AND completed_at IS NULL) OR "
            "(goal_id IS NOT NULL AND result IS NOT NULL AND completed_at IS NOT NULL)",
            name="ck_goal_command_receipts_completion_consistent",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id"],
            ["ledgers.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_command_receipts_goal_ledger",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "ledger_id",
            "idempotency_key",
            name="uq_goal_command_receipts_ledger_key",
        ),
    )
    op.create_index(
        "ix_goal_command_receipts_ledger_id",
        "goal_command_receipts",
        ["ledger_id"],
    )
    op.create_index(
        "ix_goal_command_receipts_goal_completed",
        "goal_command_receipts",
        ["goal_id", "completed_at"],
    )

    op.create_table(
        "goal_assessment_snapshots",
        sa.Column("id", uuid, nullable=False),
        sa.Column("goal_id", uuid, nullable=False),
        sa.Column("ledger_id", uuid, nullable=False),
        sa.Column("definition_revision_id", uuid, nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("evaluator_version", sa.String(64), nullable=False),
        sa.Column("scope_payload", jsonb, nullable=False),
        sa.Column("scope_fingerprint", sa.String(64), nullable=False),
        sa.Column("source_revision", sa.String(128), nullable=False),
        sa.Column("source_identity", jsonb, nullable=False),
        sa.Column("availability", sa.String(32), nullable=False),
        sa.Column("assessment", jsonb, nullable=False),
        sa.Column(
            "captured_at",
            sa.DateTime(timezone=True),
            server_default=now,
            nullable=False,
        ),
        sa.CheckConstraint(
            "availability IN ('available', 'partial', 'unavailable')",
            name="ck_goal_assessment_snapshots_availability_valid",
        ),
        sa.CheckConstraint(
            "period_end >= period_start",
            name="ck_goal_assessment_snapshots_period_valid",
        ),
        sa.ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_assessment_snapshots_goal_ledger",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["definition_revision_id", "ledger_id"],
            ["goal_definition_revisions.id", "goal_definition_revisions.ledger_id"],
            name="fk_goal_assessment_snapshots_revision_ledger",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["definition_revision_id", "goal_id"],
            ["goal_definition_revisions.id", "goal_definition_revisions.goal_id"],
            name="fk_goal_assessment_snapshots_revision_goal",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ux_goal_assessment_snapshots_identity",
        "goal_assessment_snapshots",
        [
            "goal_id",
            "definition_revision_id",
            "period_end",
            "evaluator_version",
            "scope_fingerprint",
            "source_revision",
        ],
        unique=True,
    )
    op.create_index(
        "ix_goal_assessment_snapshots_goal_period",
        "goal_assessment_snapshots",
        ["goal_id", "period_end"],
    )
    op.create_index(
        "ix_goal_assessment_snapshots_ledger_id",
        "goal_assessment_snapshots",
        ["ledger_id"],
    )

    for table in (
        "goal_definition_revisions",
        "goal_lifecycle_events",
        "goal_factor_rules",
        "goal_funding_rules",
        "goal_funding_binding_events",
        "goal_command_receipts",
        "goal_assessment_snapshots",
    ):
        _enable_all_policy(table)


def _create_goal_integrity_triggers() -> None:
    op.execute(
        """
        CREATE FUNCTION vestry_goal_history_delete_is_authorized(
            row_ledger_id uuid
        ) RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$
            SELECT row_ledger_id IS NOT NULL
               AND NULLIF(
                       current_setting(
                           'app.vestry_maintenance_purge_ledger_id', true
                       ),
                       ''
                   ) = row_ledger_id::text
               AND (
                   COALESCE(
                       (
                           SELECT role_row.rolsuper
                           FROM pg_roles AS role_row
                           WHERE role_row.rolname = session_user
                       ),
                       false
                   )
                   OR session_user IN (
                       'vestry_migration',
                       'vestry_ledger_maintenance'
                   )
               )
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION reject_direct_goal_history_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE'
               AND vestry_goal_history_delete_is_authorized(OLD.ledger_id) THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION '% is append-only; % is not allowed', TG_TABLE_NAME, TG_OP;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION protect_goal_parent_delete()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF vestry_goal_history_delete_is_authorized(OLD.ledger_id) THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION
                'Goal deletion requires an authorized ledger-scoped maintenance purge'
                USING ERRCODE = '42501';
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER goals_protect_delete
        BEFORE DELETE ON goals
        FOR EACH ROW EXECUTE FUNCTION protect_goal_parent_delete()
        """
    )
    for table in (
        "goal_definition_revisions",
        "goal_factor_rules",
        "goal_funding_rules",
        "goal_lifecycle_events",
        "goal_funding_binding_events",
        "goal_assessment_snapshots",
    ):
        op.execute(
            f"""
            CREATE TRIGGER {table}_append_only
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION reject_direct_goal_history_mutation()
            """
        )

    op.execute(
        """
        CREATE FUNCTION protect_goal_command_receipt()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF vestry_goal_history_delete_is_authorized(OLD.ledger_id) THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION 'goal_command_receipts is append-only';
            END IF;
            IF OLD.completed_at IS NOT NULL THEN
                RAISE EXCEPTION 'completed Goal command receipts are immutable';
            END IF;
            IF NEW.ledger_id <> OLD.ledger_id
               OR NEW.idempotency_key <> OLD.idempotency_key
               OR NEW.command_kind <> OLD.command_kind
               OR NEW.payload_fingerprint <> OLD.payload_fingerprint THEN
                RAISE EXCEPTION 'Goal command receipt identity is immutable';
            END IF;
            RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER goal_command_receipts_protect
        BEFORE UPDATE OR DELETE ON goal_command_receipts
        FOR EACH ROW EXECUTE FUNCTION protect_goal_command_receipt()
        """
    )
    op.execute(
        """
        CREATE FUNCTION validate_goal_command_receipt_complete()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            final_goal_id uuid;
            final_result jsonb;
            final_completed_at timestamptz;
        BEGIN
            SELECT goal_id, result, completed_at
            INTO final_goal_id, final_result, final_completed_at
            FROM goal_command_receipts
            WHERE id = NEW.id;
            IF NOT FOUND THEN
                RETURN NULL;
            END IF;
            IF final_goal_id IS NULL
               OR final_result IS NULL
               OR final_completed_at IS NULL THEN
                RAISE EXCEPTION
                    'Goal command receipt % must be complete at commit', NEW.id;
            END IF;
            RETURN NULL;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER goal_command_receipts_complete
        AFTER INSERT OR UPDATE ON goal_command_receipts
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION validate_goal_command_receipt_complete()
        """
    )

    op.execute(
        """
        CREATE FUNCTION validate_goal_definition_shape()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            revision_id uuid;
            factor_count integer;
            enabled_factor_count integer;
            primary_count integer;
            required_count integer;
            has_funding_plan boolean;
        BEGIN
            IF TG_TABLE_NAME = 'goal_definition_revisions' THEN
                IF TG_OP = 'DELETE' THEN
                    revision_id := OLD.id;
                ELSE
                    revision_id := NEW.id;
                END IF;
            ELSIF TG_OP = 'DELETE' THEN
                revision_id := OLD.definition_revision_id;
            ELSE
                revision_id := NEW.definition_revision_id;
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM goal_definition_revisions WHERE id = revision_id
            ) THEN
                RETURN NULL;
            END IF;
            SELECT count(*),
                   count(*) FILTER (WHERE enabled),
                   count(*) FILTER (
                       WHERE enabled AND presentation_role = 'primary'
                   ),
                   count(*) FILTER (
                       WHERE enabled AND health_effect = 'required'
                   )
            INTO factor_count, enabled_factor_count, primary_count, required_count
            FROM goal_factor_rules
            WHERE definition_revision_id = revision_id;
            SELECT EXISTS (
                SELECT 1 FROM goal_funding_rules
                WHERE definition_revision_id = revision_id
            ) INTO has_funding_plan;
            IF factor_count > 12 THEN
                RAISE EXCEPTION
                    'Goal definition % cannot contain more than 12 factors',
                    revision_id;
            END IF;
            IF enabled_factor_count = 0 AND NOT has_funding_plan THEN
                RAISE EXCEPTION
                    'Goal definition % requires factors or a funding plan',
                    revision_id;
            END IF;
            IF enabled_factor_count > 0 AND primary_count <> 1 THEN
                RAISE EXCEPTION
                    'Factor-backed Goal definition % requires exactly one primary factor',
                    revision_id;
            END IF;
            IF enabled_factor_count > 0 AND required_count < 1 THEN
                RAISE EXCEPTION
                    'Factor-backed Goal definition % requires an enabled required factor',
                    revision_id;
            END IF;
            RETURN NULL;
        END;
        $$
        """
    )
    for table in (
        "goal_definition_revisions",
        "goal_factor_rules",
        "goal_funding_rules",
    ):
        op.execute(
            f"""
            CREATE CONSTRAINT TRIGGER {table}_definition_shape
            AFTER INSERT OR UPDATE OR DELETE ON {table}
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION validate_goal_definition_shape()
            """
        )

    op.execute(
        """
        CREATE FUNCTION validate_goal_current_definition()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            affected_goal_id uuid;
            final_revision_id uuid;
            final_ledger_id uuid;
            final_revision_number integer;
            revision_count integer;
            latest_revision_number integer;
        BEGIN
            IF TG_TABLE_NAME = 'goals' THEN
                affected_goal_id := CASE
                    WHEN TG_OP = 'DELETE' THEN OLD.id ELSE NEW.id
                END;
            ELSE
                affected_goal_id := CASE
                    WHEN TG_OP = 'DELETE' THEN OLD.goal_id ELSE NEW.goal_id
                END;
            END IF;
            SELECT current_definition_revision_id, ledger_id
            INTO final_revision_id, final_ledger_id
            FROM goals
            WHERE id = affected_goal_id;
            IF NOT FOUND THEN
                RETURN NULL;
            END IF;
            IF final_revision_id IS NULL THEN
                RAISE EXCEPTION
                    'Goal % requires a current definition revision', affected_goal_id;
            END IF;
            SELECT revision.revision_number
            INTO final_revision_number
            FROM goal_definition_revisions AS revision
            WHERE revision.id = final_revision_id
              AND revision.goal_id = affected_goal_id
              AND revision.ledger_id = final_ledger_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION
                    'Goal % current definition revision is not owned by the Goal',
                    affected_goal_id;
            END IF;
            SELECT count(*), max(revision.revision_number)
            INTO revision_count, latest_revision_number
            FROM goal_definition_revisions AS revision
            WHERE revision.goal_id = affected_goal_id;
            IF revision_count <> latest_revision_number
               OR final_revision_number <> latest_revision_number THEN
                RAISE EXCEPTION
                    'Goal % definition revisions must be contiguous and current must be latest',
                    affected_goal_id;
            END IF;
            IF EXISTS (
                SELECT 1
                FROM goal_definition_revisions AS revision
                JOIN goal_definition_revisions AS prior
                  ON prior.goal_id = revision.goal_id
                 AND prior.revision_number = revision.revision_number - 1
                WHERE revision.goal_id = affected_goal_id
                  AND revision.effective_from < prior.effective_from
            ) THEN
                RAISE EXCEPTION
                    'Goal % definition effective dates must be monotonic',
                    affected_goal_id;
            END IF;
            RETURN NULL;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER goals_current_definition_required
        AFTER INSERT OR UPDATE OF current_definition_revision_id, ledger_id ON goals
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION validate_goal_current_definition()
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER goal_definition_revisions_current_latest
        AFTER INSERT OR UPDATE OR DELETE ON goal_definition_revisions
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION validate_goal_current_definition()
        """
    )

    op.execute(
        """
        CREATE FUNCTION validate_goal_funding_operational_state()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            affected_goal_id uuid;
            final_lifecycle_state text;
            final_binding_mode text;
            final_binding_currency text;
            final_plan_currency text;
            final_account_currency text;
            final_account_type text;
            final_account_is_system boolean;
            final_account_system_purpose text;
            final_account_archived_at timestamptz;
        BEGIN
            IF TG_TABLE_NAME = 'goals' THEN
                affected_goal_id := NEW.id;
            ELSIF TG_TABLE_NAME = 'goal_funding_bindings' THEN
                affected_goal_id := CASE
                    WHEN TG_OP = 'DELETE' THEN OLD.goal_id ELSE NEW.goal_id
                END;
            ELSIF TG_TABLE_NAME = 'goal_funding_rules' THEN
                SELECT goal.id INTO affected_goal_id
                FROM goals AS goal
                WHERE goal.current_definition_revision_id = CASE
                    WHEN TG_OP = 'DELETE' THEN OLD.definition_revision_id
                    ELSE NEW.definition_revision_id
                END
                LIMIT 1;
            ELSIF TG_TABLE_NAME = 'accounts' THEN
                SELECT binding.goal_id INTO affected_goal_id
                FROM goal_funding_bindings AS binding
                WHERE binding.funding_account_id = NEW.id
                  AND binding.active_binding
                LIMIT 1;
            END IF;
            IF affected_goal_id IS NULL THEN
                RETURN NULL;
            END IF;

            SELECT goal.lifecycle_state,
                   binding.funding_mode,
                   binding.currency,
                   plan.currency,
                   account.currency,
                   account.type,
                   account.is_system,
                   account.system_purpose,
                   account.archived_at
            INTO final_lifecycle_state,
                 final_binding_mode,
                 final_binding_currency,
                 final_plan_currency,
                 final_account_currency,
                 final_account_type,
                 final_account_is_system,
                 final_account_system_purpose,
                 final_account_archived_at
            FROM goals AS goal
            JOIN goal_funding_bindings AS binding
              ON binding.goal_id = goal.id
             AND binding.active_binding
            LEFT JOIN goal_funding_rules AS plan
              ON plan.definition_revision_id = goal.current_definition_revision_id
            JOIN accounts AS account
              ON account.id = binding.funding_account_id
             AND account.ledger_id = binding.ledger_id
            WHERE goal.id = affected_goal_id;
            IF NOT FOUND THEN
                RETURN NULL;
            END IF;
            IF final_lifecycle_state = 'archived' THEN
                RAISE EXCEPTION
                    'Archived Goal % cannot retain an active funding binding',
                    affected_goal_id;
            END IF;
            IF final_plan_currency IS NULL THEN
                RAISE EXCEPTION
                    'Funded Goal % requires a current funding plan',
                    affected_goal_id;
            END IF;
            IF final_binding_currency <> final_plan_currency
               OR final_account_currency <> final_plan_currency THEN
                RAISE EXCEPTION
                    'Goal % funding binding, plan, and account currency must match',
                    affected_goal_id;
            END IF;
            IF final_account_type <> 'asset'
               OR final_account_archived_at IS NOT NULL THEN
                RAISE EXCEPTION
                    'Goal % funding account must be an active asset account',
                    affected_goal_id;
            END IF;
            IF final_binding_mode = 'existing'
               AND final_account_is_system THEN
                RAISE EXCEPTION
                    'Existing Goal funding account % must be user-owned',
                    affected_goal_id;
            END IF;
            IF final_binding_mode = 'virtual'
               AND (
                    NOT final_account_is_system
                    OR final_account_system_purpose IS DISTINCT FROM 'goal_funding'
               ) THEN
                RAISE EXCEPTION
                    'Virtual Goal funding account % must be a Goal system account',
                    affected_goal_id;
            END IF;
            RETURN NULL;
        END;
        $$
        """
    )
    for table, events in (
        (
            "goals",
            "INSERT OR UPDATE OF lifecycle_state, current_definition_revision_id",
        ),
        ("goal_funding_bindings", "INSERT OR UPDATE OR DELETE"),
        ("goal_funding_rules", "INSERT OR UPDATE OR DELETE"),
        (
            "accounts",
            "UPDATE OF currency, type, is_system, system_purpose, archived_at",
        ),
    ):
        op.execute(
            f"""
            CREATE CONSTRAINT TRIGGER {table}_goal_funding_state
            AFTER {events} ON {table}
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION validate_goal_funding_operational_state()
            """
        )


def upgrade() -> None:
    # One-shot cutover: legacy Goal aggregates are intentionally not translated
    # into the canonical definition/factor/funding state machines. Preserve any
    # money held by retired virtual Goal accounts by making those accounts
    # ordinary user-owned assets before deleting the obsolete Goal graph.
    op.execute(
        """
        UPDATE accounts AS account
        SET is_system = false,
            system_purpose = NULL
        WHERE account.is_system
          AND account.system_purpose = 'goal_savings'
          AND EXISTS (
              SELECT 1
              FROM goal_savings_profiles AS profile
              WHERE profile.funding_account_id = account.id
                AND profile.ledger_id = account.ledger_id
                AND profile.funding_mode = 'virtual'
          )
        """
    )
    op.execute("DELETE FROM goal_funding_sources")
    op.execute("DELETE FROM goal_evaluation_snapshots")
    op.execute("DELETE FROM goal_savings_profiles")
    op.execute("DELETE FROM goals")

    _create_domain_tables()
    op.add_column(
        "goals",
        sa.Column(
            "lifecycle_state",
            sa.String(32),
            nullable=True,
        ),
    )
    op.add_column(
        "goals",
        sa.Column(
            "current_definition_revision_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )

    op.execute("ALTER TABLE goal_savings_profiles RENAME TO goal_funding_bindings")
    op.execute(
        "ALTER TABLE goal_funding_bindings "
        "RENAME CONSTRAINT goal_savings_profiles_pkey "
        "TO goal_funding_bindings_pkey"
    )
    op.execute(
        "ALTER INDEX ix_goal_savings_profiles_ledger_id RENAME TO ix_goal_funding_bindings_ledger_id"
    )
    op.execute(
        "ALTER INDEX ix_goal_savings_profiles_funding_account_id RENAME TO ix_goal_funding_bindings_funding_account_id"
    )
    op.execute(
        "ALTER INDEX ux_goal_savings_profiles_active_account RENAME TO ux_goal_funding_bindings_active_account"
    )
    op.execute(
        "ALTER TABLE goal_funding_bindings RENAME CONSTRAINT ck_goal_savings_profiles_funding_mode_valid TO ck_goal_funding_bindings_funding_mode_valid"
    )
    for constraint_name in (
        "goal_savings_profiles_goal_id_fkey",
        "goal_savings_profiles_ledger_id_fkey",
        "goal_savings_profiles_funding_account_id_fkey",
    ):
        op.drop_constraint(
            constraint_name,
            "goal_funding_bindings",
            type_="foreignkey",
        )
    op.drop_constraint(
        "ck_goal_savings_profiles_target_positive",
        "goal_funding_bindings",
        type_="check",
    )
    op.drop_column("goal_funding_bindings", "target_amount")
    op.add_column(
        "goal_funding_bindings",
        sa.Column(
            "revision_number",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
    )
    op.create_check_constraint(
        "ck_goal_funding_bindings_revision_positive",
        "goal_funding_bindings",
        "revision_number > 0",
    )
    op.create_check_constraint(
        "ck_goal_funding_bindings_active_closed_consistent",
        "goal_funding_bindings",
        "(active_binding = true AND closed_at IS NULL) OR "
        "(active_binding = false AND closed_at IS NOT NULL)",
    )
    op.execute("UPDATE goal_funding_bindings SET currency = upper(currency)")
    op.create_check_constraint(
        "ck_goal_funding_bindings_currency_valid",
        "goal_funding_bindings",
        "currency ~ '^[A-Z]{3}$'",
    )
    op.create_foreign_key(
        "fk_goal_funding_bindings_goal_ledger",
        "goal_funding_bindings",
        "goals",
        ["goal_id", "ledger_id"],
        ["id", "ledger_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_goal_funding_bindings_account_ledger",
        "goal_funding_bindings",
        "accounts",
        ["ledger_id", "funding_account_id"],
        ["ledger_id", "id"],
        ondelete="RESTRICT",
    )
    for constraint_name in (
        "goal_funding_sources_goal_id_fkey",
        "goal_funding_sources_ledger_id_fkey",
        "goal_funding_sources_source_account_id_fkey",
    ):
        op.drop_constraint(
            constraint_name,
            "goal_funding_sources",
            type_="foreignkey",
        )
    op.alter_column(
        "goal_funding_sources",
        "contributed_amount",
        existing_type=sa.Numeric(18, 2),
        type_=sa.Numeric(24, 4),
        existing_nullable=False,
    )
    op.alter_column(
        "goal_funding_sources",
        "outstanding_amount",
        existing_type=sa.Numeric(18, 2),
        type_=sa.Numeric(24, 4),
        existing_nullable=False,
    )
    op.create_foreign_key(
        "fk_goal_funding_sources_goal_ledger",
        "goal_funding_sources",
        "goals",
        ["goal_id", "ledger_id"],
        ["id", "ledger_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_goal_funding_sources_account_ledger",
        "goal_funding_sources",
        "accounts",
        ["ledger_id", "source_account_id"],
        ["ledger_id", "id"],
        ondelete="RESTRICT",
    )
    op.execute(
        "DROP POLICY IF EXISTS goal_savings_profiles_owner_all ON goal_funding_bindings"
    )
    _enable_all_policy("goal_funding_bindings")
    op.create_foreign_key(
        "fk_goals_current_definition_owned",
        "goals",
        "goal_definition_revisions",
        ["current_definition_revision_id", "id"],
        ["id", "goal_id"],
        ondelete="RESTRICT",
        deferrable=True,
        initially="DEFERRED",
    )
    op.alter_column("goals", "lifecycle_state", nullable=False, server_default="draft")
    op.create_check_constraint(
        "ck_goals_lifecycle_state_valid",
        "goals",
        "lifecycle_state IN ('draft', 'active', 'paused', 'archived')",
    )
    op.create_index("ix_goals_lifecycle_state", "goals", ["lifecycle_state"])
    op.create_index(
        "ix_goals_current_definition_revision_id",
        "goals",
        ["current_definition_revision_id"],
    )
    op.create_index(
        "ix_goals_ledger_lifecycle", "goals", ["ledger_id", "lifecycle_state"]
    )

    op.drop_table("goal_evaluation_snapshots")
    for index in (
        "ix_goals_ledger_status_priority",
        "ix_goals_kind",
        "ix_goals_priority",
        "ix_goals_status",
        "ix_goals_template_id",
    ):
        op.drop_index(index, table_name="goals")
    for constraint in (
        "ck_goals_status_valid",
        "ck_goals_priority_valid",
        "ck_goals_kind_valid",
        "ck_goals_scope_type_valid",
    ):
        op.drop_constraint(constraint, "goals", type_="check")
    for column in (
        "title",
        "template_id",
        "kind",
        "status",
        "priority",
        "scope_type",
        "scope_ref_id",
        "scope_value",
        "primary_metric",
        "guardrails",
        "target_date",
        "metadata",
    ):
        op.drop_column("goals", column)

    _create_goal_integrity_triggers()


def downgrade() -> None:
    raise RuntimeError(
        "The retired Goal contract cannot represent revisioned definitions and factor health"
    )
