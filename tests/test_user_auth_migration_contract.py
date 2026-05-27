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
    memory_text = (ROOT / "vestry/infrastructure/rag/memory.py").read_text()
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
