from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_supabase_bootstrap_declares_core_project_objects() -> None:
    bootstrap = (ROOT / "supabase/bootstrap/001_project_bootstrap.sql").read_text()

    assert "create schema if not exists app" in bootstrap.lower()
    assert "create schema if not exists memory" in bootstrap.lower()
    assert "create extension if not exists pgcrypto" in bootstrap.lower()
    assert "create extension if not exists vector" in bootstrap.lower()
    assert "create role vestry_app" in bootstrap.lower()
    assert "create role vestry_memory" in bootstrap.lower()
    assert "alter role vestry_app login password" in bootstrap.lower()
    assert "alter role vestry_memory login password" in bootstrap.lower()
    assert "alter role vestry_migration login password" in bootstrap.lower()
    assert "search_path = app, public" in bootstrap.lower()
    assert "search_path = memory, public" in bootstrap.lower()
    assert "for role vestry_migration" not in bootstrap.lower()
    assert "storage.buckets" in bootstrap.lower()
    assert "'avatars'" in bootstrap
    assert "bypassrls" not in bootstrap.lower()


def test_supabase_migration_role_sets_own_default_privileges() -> None:
    defaults = (
        ROOT / "supabase/bootstrap/003_migration_default_privileges.sql"
    ).read_text()

    assert "run as vestry_migration" in defaults.lower()
    assert "alter default privileges in schema app" in defaults.lower()
    assert "grant select, insert, update, delete on tables to vestry_app" in defaults
    assert "alter default privileges in schema memory" in defaults.lower()
    assert (
        "grant select, insert, update, delete on tables to vestry_memory"
        in defaults
    )


def test_supabase_memory_bootstrap_freezes_runtime_rag_tables_and_rls() -> None:
    bootstrap = (ROOT / "supabase/bootstrap/002_memory_schema.sql").read_text()

    assert "create table if not exists rag_conversations" in bootstrap.lower()
    assert "create table if not exists rag_tool_continuations" in bootstrap.lower()
    assert "create table if not exists rag_memory_curated" in bootstrap.lower()
    assert "create table if not exists automations" in bootstrap.lower()
    assert "create table if not exists automation_runs" in bootstrap.lower()
    assert "create table if not exists automation_run_attempts" in bootstrap.lower()
    assert "create table if not exists rag_memory_dream_runs" not in bootstrap.lower()
    assert "rag_memory_dream_run_events" not in bootstrap.lower()
    assert "rag_user_dream_preferences" not in bootstrap.lower()
    assert "embedding vector(:embedding_dim)" in bootstrap.lower()
    assert "current_setting('app.current_user_id', true)" in bootstrap
    assert "enable row level security" in bootstrap.lower()
    assert "rag_conversations_owner_all" in bootstrap
    assert "rag_tool_continuations_owner_all" in bootstrap
    assert "automation_run_attempts_owner_all" in bootstrap
    assert "using hnsw" in bootstrap.lower()
    assert "using ivfflat" in bootstrap.lower()


def test_tool_execution_attempt_audit_is_append_only_and_payload_free() -> None:
    bootstrap = (ROOT / "supabase/bootstrap/002_memory_schema.sql").read_text()
    migration = (
        ROOT
        / "supabase/migrations/20260722050000_tool_execution_attempt_audit.sql"
    ).read_text()

    for source in (bootstrap, migration):
        normalized = source.lower()
        assert "rag_intent_tool_execution_attempts" in normalized
        assert "logical_admitted" in normalized
        assert "deduplicated" in normalized
        assert "physical_started" in normalized
        assert "physical_completed" in normalized
        assert "source_revision" in normalized
        assert "semantic_key" in normalized
        assert "unique (user_id, session_id, run_id, attempt_id, stage)" in normalized
        table = normalized.split(
            "rag_intent_tool_execution_attempts", 1
        )[1].split(");", 1)[0]
        assert "arguments json" not in table
        assert "output json" not in table

    assert (
        "revoke update, delete on rag_intent_tool_execution_attempts "
        "from vestry_memory"
    ) in migration.lower()
    assert "for select using" in migration.lower()
    assert "for insert with check" in migration.lower()


def test_chat_run_lifecycle_install_repairs_only_known_legacy_shapes() -> None:
    bootstrap = (ROOT / "supabase/bootstrap/002_memory_schema.sql").read_text()
    migration = (
        ROOT
        / "supabase/migrations/20260722060000_chat_run_lifecycle_invariants.sql"
    ).read_text()

    for source in (bootstrap, migration):
        normalized = source.lower()
        assert "permission_result.seq = redundant.seq - 1" in normalized
        assert "permission_result.event->>'event' = 'tool_result'" in normalized
        assert "chat_run_events contains multiple starts for one run" in normalized
        assert "idx_chat_run_events_one_start" in normalized
        assert "idx_chat_run_events_one_terminal" in normalized
