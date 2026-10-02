from __future__ import annotations

from pathlib import Path

from vestry.automation.schema import build_local_automation_schema_sql

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20260710000100_automation_runtime.sql"
DREAM_V2_MIGRATION = (
    ROOT / "supabase/migrations/20260722040000_dream_structured_commit.sql"
)
PUBLICATION_V2_MIGRATION = (
    ROOT / "supabase/migrations/20260815010000_automation_publication_metadata.sql"
)
PROJECTION_NOTIFICATION_MIGRATION = (
    ROOT / "supabase/migrations/20260815020000_automation_projection_notifications.sql"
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
        (ROOT / "supabase/migrations/20260710000300_automation_attempt_sessions.sql")
        .read_text()
        .lower()
    )

    assert "alter table memory.automations\n    drop column if exists session_id" in sql
    assert (
        "alter table memory.automation_runs\n    drop column if exists session_id"
        in sql
    )
    assert "alter table memory.automation_run_attempts" in sql
    assert "add column if not exists session_id text" in sql


def test_memory_service_bootstraps_automation_schema_for_local_desktop() -> None:
    memory_source = (ROOT / "vestry/infrastructure/runtime_store/store.py").read_text()
    schema_source = (ROOT / "vestry/automation/schema.py").read_text().lower()

    assert "ensure_automation_schema" in memory_source
    assert "create table if not exists memory.automations" in schema_source
    assert "create table if not exists memory.automation_runs" in schema_source
    assert "create table if not exists memory.automation_run_attempts" in schema_source
    assert "definition_version integer not null default 1" in schema_source


def test_publication_result_migration_matches_the_actual_legacy_shape() -> None:
    local_bootstrap = build_local_automation_schema_sql(
        memory_table_schema="public"
    ).lower()
    supabase_migration = PUBLICATION_V2_MIGRATION.read_text().lower()

    for source in (local_bootstrap, supabase_migration):
        assert "result ? 'verified'" in source
        assert "result->>'schema_version' = '1'" not in source
        assert "result - 'title' - 'summary' - 'verified'" in source
        assert "'publication_verification_status', 'unavailable'" in source

    assert "automation-run-result-publication-shape-v2" in local_bootstrap


def test_projection_notifications_are_owned_by_database_mutations() -> None:
    local_bootstrap = build_local_automation_schema_sql(
        memory_table_schema="public"
    ).lower()
    supabase_migration = PROJECTION_NOTIFICATION_MIGRATION.read_text().lower()

    for source in (local_bootstrap, supabase_migration):
        assert "publish_automation_projection_change" in source
        assert "pg_notify" in source
        assert "automations_projection_change" in source
        assert "automation_runs_projection_change" in source
        assert "automation_attempts_projection_change" in source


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
    local_bootstrap = build_local_automation_schema_sql(
        memory_table_schema="public"
    ).lower()

    for source in (migration, local_bootstrap):
        normalized = source.replace("memory.", "").replace('"public".', "")
        assert "contains_retired_dream_tool" in normalized
        assert "update rag_tool_continuations" in normalized
        assert "status = 'completed'" in normalized
        assert "update rag_intent_checkpoints" in normalized
        assert "status = 'abandoned'" in normalized
        assert "update automation_run_attempts" in normalized
        assert "dream_tool_contract_retired" in normalized
        assert "status in ('running', 'needs_approval')" in normalized
        assert "aliases" not in normalized


def test_desktop_dream_v2_bootstrap_uses_local_memory_table_schema() -> None:
    public_bootstrap = build_local_automation_schema_sql(
        memory_table_schema="public"
    ).lower()
    custom_bootstrap = build_local_automation_schema_sql(
        memory_table_schema='custom"schema'
    ).lower()
    migration = DREAM_V2_MIGRATION.read_text().lower()
    memory_owned_tables = (
        "rag_intent_tool_executions",
        "rag_intent_checkpoints",
        "rag_tool_continuations",
    )

    # The local SQL binds RAG references to RuntimeStore's active schema.
    # Supabase owns the separate, statically migrated `memory` schema.
    for table in memory_owned_tables:
        assert f'"public".{table}' in public_bootstrap
        assert f'"custom""schema".{table}' in custom_bootstrap
        assert f"memory.{table}" in migration

    assert "__vestry_memory_table_schema__" not in public_bootstrap
