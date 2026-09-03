from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic/versions/20260711_0042_ai_onboarding.py"
FORM_MIGRATION = (
    ROOT / "alembic/versions/20260903_0094_replace_conversational_onboarding.py"
)


def test_migration_grandfathers_existing_and_initializes_new_users() -> None:
    source = MIGRATION.read_text()

    assert 'revision = "20260711_0042"' in source
    assert 'down_revision = "20260711_0041"' in source
    assert '"user_onboarding"' in source
    assert "status IN ('not_started', 'in_progress', 'completed')" in source
    assert "INSERT INTO user_onboarding" in source
    assert "FROM user_profiles" in source
    assert "FROM app_users" in source
    assert "'completed'" in source
    assert "'not_started'" in source
    assert "CREATE TRIGGER user_profiles_initialize_onboarding" in source
    assert "CREATE TRIGGER app_users_initialize_onboarding" in source
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert 'sa.Column("apply_token"' in source
    assert 'sa.Column("apply_started_at"' in source
    assert "ck_user_onboarding_apply_claim_complete" in source
    assert "current_setting('app.current_user_id', true)" in source
    assert source.count("SECURITY DEFINER") == 2
    assert source.count("SET search_path = {quoted_schema}, pg_temp") == 2


def test_onboarding_migration_module_imports_in_isolation() -> None:
    spec = importlib.util.spec_from_file_location("onboarding_migration", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)

    spec.loader.exec_module(module)

    assert module.revision == "20260711_0042"


def test_form_migration_replaces_and_removes_old_incomplete_sessions() -> None:
    source = FORM_MIGRATION.read_text()

    assert 'revision: str = "20260903_0094"' in source
    assert 'down_revision: str | None = "20260827_0093"' in source
    assert "DELETE FROM user_onboarding WHERE status <> 'completed'" in source
    assert '"draft",' in source
    assert 'sa.Column("version",' in source
    assert '"session_id"' in source
    assert '"steps"' in source
    assert "def _restore_legacy_bootstrap_functions()" in source
    assert "def downgrade()" in source
    assert "raise RuntimeError" not in source
