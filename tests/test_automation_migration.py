from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20260710000100_automation_runtime.sql"


def test_automation_runtime_migration_is_owner_scoped_and_claim_safe() -> None:
    sql = MIGRATION.read_text().lower()

    assert "create table if not exists memory.automations" in sql
    assert "create table if not exists memory.automation_runs" in sql
    assert "create table if not exists memory.automation_run_attempts" in sql
    assert "definition_version integer not null default 1" in sql
    assert "enable row level security" in sql
    assert "current_setting('app.current_user_id', true)" in sql
    assert "automations_owner_all" in sql
    assert "automation_runs_owner_all" in sql
    assert "automation_run_attempts_owner_all" in sql
    assert "where status = 'queued'" in sql
    assert "where status in ('running', 'needs_approval')" in sql
    assert "list_runnable_automation_user_ids" in sql
    assert "security definer" in sql
    assert "set search_path = memory, pg_temp" in sql
    assert "revoke all" in sql and "from public" in sql
    assert "grant execute" in sql and "to vestry_memory" in sql
    definition_sql, run_sql = sql.split(
        "create table if not exists memory.automation_runs", 1
    )
    run_sql, _attempt_sql = run_sql.split(
        "create table if not exists memory.automation_run_attempts", 1
    )
    assert "session_id" not in definition_sql
    assert "session_id" not in run_sql


def test_attempt_session_migration_drops_definition_and_run_sessions() -> None:
    sql = (
        ROOT
        / "supabase/migrations/20260710000300_automation_attempt_sessions.sql"
    ).read_text().lower()

    assert "alter table memory.automations\n    drop column if exists session_id" in sql
    assert (
        "alter table memory.automation_runs\n    drop column if exists session_id"
        in sql
    )
    assert "alter table memory.automation_run_attempts" in sql
    assert "add column if not exists session_id text" in sql


def test_memory_service_bootstraps_automation_schema_for_local_desktop() -> None:
    memory_source = (
        ROOT / "vestry/infrastructure/rag/memory.py"
    ).read_text()
    schema_source = (ROOT / "vestry/automation/schema.py").read_text().lower()

    assert "ensure_automation_schema" in memory_source
    assert "create table if not exists memory.automations" in schema_source
    assert "create table if not exists memory.automation_runs" in schema_source
    assert "create table if not exists memory.automation_run_attempts" in schema_source
    assert "definition_version integer not null default 1" in schema_source


def test_supabase_fresh_bootstrap_contains_automation_runtime() -> None:
    sql = (ROOT / "supabase/bootstrap/002_memory_schema.sql").read_text().lower()

    assert "create table if not exists automations" in sql
    assert "create table if not exists automation_runs" in sql
    assert "create table if not exists automation_run_attempts" in sql
    assert "definition_version integer not null default 1" in sql
    assert "create policy automations_owner_all" in sql
    assert "create policy automation_runs_owner_all" in sql
    assert "create policy automation_run_attempts_owner_all" in sql


def test_cloud_and_local_dream_backfills_share_the_safety_contract() -> None:
    cloud = (
        ROOT
        / "supabase/migrations/20260710000200_migrate_dream_to_automation.sql"
    ).read_text().lower()
    local = (ROOT / "vestry/automation/schema.py").read_text().lower()

    for source in (cloud, local):
        assert "from public.rag_memory_curated" in source
        assert "from memory.rag_memory_curated" in source
        assert "from public.rag_profile_signals" in source
        assert "from memory.rag_profile_signals" in source
        assert "from public.rag_user_dream_preferences" in source
        assert "from memory.rag_user_dream_preferences" in source
        assert "(user_id, preference)" in source
        assert "'paused'" in source
        assert "'migrated_requires_enable'" in source
        assert "'force', false" in source
        assert "drop table if exists public.rag_memory_dream" not in source
        assert "drop table if exists memory.rag_memory_dream" not in source
        assert "drop table if exists public.rag_memory_dream_runs" not in source
        assert "drop table if exists memory.rag_memory_dream_runs" not in source
        assert "drop table if exists public.rag_user_dream_preferences" not in source
        assert "drop table if exists memory.rag_user_dream_preferences" not in source
