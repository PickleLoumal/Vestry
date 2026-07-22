from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20260710000100_automation_runtime.sql"
DREAM_V2_MIGRATION = (
    ROOT / "supabase/migrations/20260722040000_dream_structured_commit.sql"
)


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


def test_automation_runtime_has_no_dream_specific_bootstrap() -> None:
    sources = [
        (ROOT / "vestry/automation/schema.py").read_text().lower(),
        MIGRATION.read_text().lower(),
        (ROOT / "supabase/bootstrap/002_memory_schema.sql").read_text().lower(),
    ]

    for source in sources:
        assert "memory_dream_consolidate" not in source
        assert "rag_profile_signals" not in source
        assert "rag_memory_consolidation_log" not in source
        assert "template_id" not in source
        assert "triggers jsonb not null" in source
        assert "'scheduled', 'event', 'manual'" in source


def test_dream_v2_migration_terminalizes_retired_inflight_contracts() -> None:
    migration = DREAM_V2_MIGRATION.read_text().lower()
    local_bootstrap = (ROOT / "vestry/automation/schema.py").read_text().lower()

    for source in (migration, local_bootstrap):
        assert "contains_retired_dream_tool" in source
        assert "update memory.rag_tool_continuations" in source
        assert "status = 'completed'" in source
        assert "update memory.rag_intent_checkpoints" in source
        assert "status = 'abandoned'" in source
        assert "update memory.automation_run_attempts" in source
        assert "dream_tool_contract_retired" in source
        assert "status in ('running', 'needs_approval')" in source
        assert "aliases" not in source
