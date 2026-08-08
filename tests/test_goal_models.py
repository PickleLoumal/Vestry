from __future__ import annotations

import ast
from pathlib import Path

from sqlalchemy.dialects.postgresql import JSONB, UUID

from vestry.ledger.models import (
    GoalDefinitionRevisionModel,
    GoalFactorRuleModel,
    GoalFundingBindingModel,
    GoalLifecycleEventModel,
    GoalModel,
)

ROOT = Path(__file__).resolve().parents[1]


def test_goal_root_stores_only_identity_and_lifecycle() -> None:
    columns = GoalModel.__table__.c

    assert GoalModel.__table__.name == "goals"
    assert isinstance(columns.id.type, UUID)
    assert set(columns.keys()) == {
        "id",
        "ledger_id",
        "lifecycle_state",
        "current_definition_revision_id",
        "created_at",
        "updated_at",
    }


def test_definition_factor_and_lifecycle_history_are_separate_tables() -> None:
    revision_columns = GoalDefinitionRevisionModel.__table__.c
    factor_columns = GoalFactorRuleModel.__table__.c
    lifecycle_columns = GoalLifecycleEventModel.__table__.c

    assert GoalDefinitionRevisionModel.__table__.name == "goal_definition_revisions"
    assert GoalFactorRuleModel.__table__.name == "goal_factor_rules"
    assert GoalLifecycleEventModel.__table__.name == "goal_lifecycle_events"
    assert isinstance(revision_columns.metadata.type, JSONB)
    assert isinstance(factor_columns.scope.type, JSONB)
    assert isinstance(factor_columns.window.type, JSONB)
    assert "goals.id" in {
        key.target_fullname for key in revision_columns.goal_id.foreign_keys
    }
    assert "goal_definition_revisions.id" in {
        key.target_fullname
        for key in factor_columns.definition_revision_id.foreign_keys
    }
    assert "goals.id" in {
        key.target_fullname for key in lifecycle_columns.goal_id.foreign_keys
    }


def test_funding_binding_is_not_a_goal_definition_or_health_state() -> None:
    columns = GoalFundingBindingModel.__table__.c

    assert GoalFundingBindingModel.__table__.name == "goal_funding_bindings"
    assert "funding_account_id" in columns
    assert "active_binding" in columns
    assert "status" not in columns
    assert "health" not in columns


def test_factor_driven_migration_replaces_legacy_goal_contract() -> None:
    migration = ROOT / "alembic/versions/20260807_0084_factor_driven_goals.py"
    text = migration.read_text()

    module = ast.parse(text)
    down_revision = next(
        node.value.value
        for node in module.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "down_revision"
        and isinstance(node.value, ast.Constant)
    )

    assert down_revision == "20260805_0083"
    assert '"goal_definition_revisions"' in text
    assert '"goal_factor_rules"' in text
    assert '"goal_lifecycle_events"' in text
    assert "ALTER TABLE goal_savings_profiles RENAME TO goal_funding_bindings" in text
    assert 'op.execute("DELETE FROM goals")' in text
    assert "INSERT INTO goal_definition_revisions" not in text
    assert "INSERT INTO goal_factor_rules" not in text
    assert "INSERT INTO goal_assessment_snapshots" not in text
    assert "legacy_unverifiable" not in text
    assert '"status",' in text
    assert '"primary_metric",' in text


def test_goal_migration_owns_account_and_funding_source_integrity_at_0084() -> None:
    migration = ROOT / "alembic/versions/20260807_0084_factor_driven_goals.py"
    text = migration.read_text()

    account_unique = text.index('"uq_accounts_ledger_id_id"')
    binding_account_fk = text.index('"fk_goal_funding_bindings_account_ledger"')
    source_account_fk = text.index('"fk_goal_funding_sources_account_ledger"')
    assert account_unique < binding_account_fk
    assert account_unique < source_account_fk
    assert "goal_savings_profiles_funding_account_id_fkey" in text
    assert "goal_funding_sources_source_account_id_fkey" in text
    assert "goal_savings_profiles_pkey" in text
    assert "goal_funding_bindings_pkey" in text
    assert "type_=sa.Numeric(24, 4)" in text


def test_goal_migration_has_no_legacy_factor_mapping_path() -> None:
    migration = ROOT / "alembic/versions/20260807_0084_factor_driven_goals.py"
    text = migration.read_text()

    for retired_mapping in (
        "migration_problem",
        "critical_boundary_missing",
        "legacy_payload",
        "legacy-goal-evaluator",
        "retired_lifecycle_state",
        "migrated_to",
    ):
        assert retired_mapping not in text
    assert "DELETE FROM goal_evaluation_snapshots" in text
    assert 'op.drop_table("goal_evaluation_snapshots")' in text


def test_goal_migration_detaches_virtual_money_before_destructive_cutover() -> None:
    migration = ROOT / "alembic/versions/20260807_0084_factor_driven_goals.py"
    text = migration.read_text()

    detach = text.index("SET is_system = false")
    delete_sources = text.index('op.execute("DELETE FROM goal_funding_sources")')
    delete_goals = text.index('op.execute("DELETE FROM goals")')
    create_domain = text.index("_create_domain_tables()", detach)
    assert detach < delete_sources < delete_goals < create_domain
    assert "profile.funding_mode = 'virtual'" in text
    assert "system_purpose = NULL" in text


def test_goal_migration_enforces_funding_final_state_at_commit() -> None:
    migration = ROOT / "alembic/versions/20260807_0084_factor_driven_goals.py"
    text = migration.read_text()

    assert "CREATE FUNCTION validate_goal_funding_operational_state()" in text
    assert "Archived Goal % cannot retain an active funding binding" in text
    assert "funding binding, plan, and account currency must match" in text
    assert '("goal_funding_bindings", "INSERT OR UPDATE OR DELETE")' in text
    assert '("goal_funding_rules", "INSERT OR UPDATE OR DELETE")' in text
    assert 'CREATE CONSTRAINT TRIGGER {table}_goal_funding_state' in text
    assert text.count("DEFERRABLE INITIALLY DEFERRED") >= 5


def test_goal_database_contract_closes_registry_revision_and_delete_bypasses() -> None:
    migration = ROOT / "alembic/versions/20260807_0084_factor_driven_goals.py"
    text = migration.read_text()

    revision_constraints = {
        constraint.name
        for constraint in GoalDefinitionRevisionModel.__table__.constraints
    }
    factor_constraints = {
        constraint.name for constraint in GoalFactorRuleModel.__table__.constraints
    }
    assert "ck_goal_definition_revisions_number_positive" in revision_constraints
    assert "ck_goal_factor_rules_metric_catalog_valid" in factor_constraints
    assert "ck_goal_factor_rules_scope_canonical" in factor_constraints
    assert "ck_goal_factor_rules_catalog_direction" in factor_constraints
    assert "ck_goal_factor_rules_position_nonnegative" in factor_constraints

    assert "CREATE FUNCTION validate_goal_factor_registry_contract()" in text
    assert "goal_factor_rules_registry_contract" in text
    assert "goal_definition_revisions_current_latest" in text
    assert "definition effective dates must be monotonic" in text
    assert "CREATE TRIGGER goals_protect_delete" in text
    assert "vestry_goal_history_delete_is_authorized(OLD.ledger_id)" in text
    assert "pg_trigger_depth() > 1" not in text
