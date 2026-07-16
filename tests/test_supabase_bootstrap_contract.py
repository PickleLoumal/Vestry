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
