from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_user_auth_schema_is_owned_by_alembic_migration() -> None:
    migration = ROOT / "alembic/versions/20260503_0026_user_auth_tenancy.py"
    assert migration.exists()
    text = migration.read_text()
    assert 'op.create_table("app_users"' in text
    assert 'op.add_column("ledgers"' in text
    assert "owner_user_id" in text


def test_user_auth_schema_is_not_created_at_runtime() -> None:
    memory_text = (ROOT / "vestry/infrastructure/runtime_store/store.py").read_text()
    ledger_base_text = (ROOT / "vestry/ledger/repositories/base.py").read_text()

    assert "CREATE TABLE IF NOT EXISTS app_users" not in memory_text
    assert (
        "ALTER TABLE ledgers ADD COLUMN IF NOT EXISTS owner_user_id"
        not in ledger_base_text
    )


def test_supabase_user_profiles_schema_is_owned_by_alembic_migration() -> None:
    migrations = list((ROOT / "alembic/versions").glob("*_supabase_user_profiles.py"))
    assert len(migrations) == 1
    text = migrations[0].read_text()

    assert 'op.create_table("user_profiles"' in text
    assert "auth_user_id" in text
    assert "legacy_app_user_id" in text
    assert "ENABLE ROW LEVEL SECURITY" in text
    assert "current_setting('app.current_user_id', true)" in text


def test_user_profiles_rls_allows_owner_scoped_bootstrap_insert() -> None:
    migration_text = "\n".join(
        path.read_text()
        for path in sorted((ROOT / "alembic/versions").glob("*.py"))
        if "user_profiles" in path.read_text()
    )

    assert "user_profiles_owner_insert" in migration_text
    assert "FOR INSERT" in migration_text
    assert (
        "auth_user_id::text = current_setting('app.current_user_id', true)"
        in migration_text
    )


def test_local_workspace_owner_schema_is_owned_by_alembic_migration() -> None:
    migration = (
        ROOT / "alembic/versions/20260628_0040_user_profiles_owner_insert_policy.py"
    )
    text = migration.read_text()

    assert "op.create_table(" in text
    assert '"local_workspace_owner"' in text
    assert "auth_user_id" in text
    assert "ck_local_workspace_owner_singleton" in text
    assert "id = 1" in text


def test_starter_expert_marker_preserves_existing_users_and_flags_new_users() -> None:
    migration = ROOT / "alembic/versions/20260803_0078_starter_experts.py"
    text = migration.read_text()

    assert '"starter_experts_initialized"' in text
    assert "server_default=sa.true()" in text
    assert "server_default=sa.false()" in text
    assert 'down_revision = "20260802_0077"' in text
