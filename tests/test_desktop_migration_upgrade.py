"""Upgrade a populated predecessor schema using the actual desktop migrations.

All data is synthetic, in a new embedded PostgreSQL cluster. Never use a live
desktop home or silently skip this release gate when a test DSN is absent.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory

from vestry.desktop.embedded_pg import EmbeddedPostgres, EmbeddedPostgresError

ROOT = Path(__file__).resolve().parents[1]


def test_populated_0101_upgrades_with_real_deferred_account_trigger(tmp_path):
    postgres = EmbeddedPostgres(tmp_path / "home", preferred_port=38702)
    try:
        runtime = postgres.ensure_running()
        for database in ("vestry_ledger", "vestry_rag"):
            postgres.ensure_database(runtime, database)
        environment = {
            **os.environ,
            "VESTRY_RUNTIME_MODE": "local_app",
            "VESTRY_DATA_HOME": str(tmp_path / "home"),
            "LEDGER_DB_LOCAL_DSN": runtime.dsn("vestry_ledger"),
            "RUNTIME_DB_LOCAL_DSN": runtime.dsn("vestry_rag"),
            "LEDGER_DB_LOCAL_SCHEMA": "public",
            "VESTRY_SESSION_SECRET": "synthetic-migration-test",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "",
        }

        def upgrade(revision):
            result = subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", revision],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
                timeout=120,
            )
            assert result.returncode == 0, result.stdout + result.stderr

        def sql(statement):
            return postgres.execute_sql(runtime, "vestry_ledger", statement).strip()

        upgrade("20260916_0101")
        assert (
            sql("""
            SELECT tgdeferrable AND tginitdeferred AND tgenabled = 'O'
            FROM pg_trigger WHERE tgname = 'accounts_journal_shape_gate'
        """)
            == "t"
        )
        sql("""
            INSERT INTO ledgers (id, name, reporting_currency, owner_user_id)
            VALUES ('00000000-0000-0000-0000-000000000001',
                    'Upgrade fixture', 'HKD', 'upgrade-test');
            INSERT INTO accounts
                (id, ledger_id, name, type, currency, opening_balance,
                 include_in_net_worth, is_liquid, display_order)
            SELECT ('00000000-0000-0000-0000-' || lpad(n::text, 12, '0'))::uuid,
                   '00000000-0000-0000-0000-000000000001',
                   'Account ' || n, 'asset', 'HKD', 0, true, liquid, n
            FROM (VALUES (1, NULL::boolean), (2, false), (3, true)) AS a(n, liquid);
        """)
        before = sql(
            "SELECT id, name, currency, opening_balance FROM accounts ORDER BY id"
        )

        # Independently demonstrate the exact old UPDATE + DDL failure on the
        # real schema; psql connection closure rolls this transaction back.
        with pytest.raises(EmbeddedPostgresError, match="pending trigger events"):
            sql("""
                BEGIN;
                UPDATE accounts SET is_liquid = true WHERE is_liquid IS NULL;
                ALTER TABLE accounts ALTER COLUMN is_liquid SET NOT NULL;
                COMMIT;
            """)
        assert sql("SELECT version_num FROM alembic_version") == "20260916_0101"
        assert sql("SELECT count(*) FROM accounts WHERE is_liquid IS NULL") == "1"

        upgrade("head")
        assert (
            sql("SELECT version_num FROM alembic_version")
            == ScriptDirectory(str(ROOT / "alembic")).get_current_head()
        )
        assert sql("SELECT is_liquid FROM accounts ORDER BY id") == "t\nt\nt"
        assert (
            sql("SELECT id, name, currency, opening_balance FROM accounts ORDER BY id")
            == before
        )
        assert (
            sql("""
            SELECT tgdeferrable AND tginitdeferred AND tgenabled = 'O'
            FROM pg_trigger WHERE tgname = 'accounts_journal_shape_gate'
        """)
            == "t"
        )
        assert (
            sql("""
            SELECT is_nullable FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'accounts'
              AND column_name = 'is_liquid'
        """)
            == "NO"
        )
        # Restarting an already upgraded installation must be a no-op.
        upgrade("head")
        assert (
            sql("SELECT id, name, currency, opening_balance FROM accounts ORDER BY id")
            == before
        )
    finally:
        postgres.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("already_hardcut", [False, True])
async def test_runtime_hardcut_preserves_history_and_is_idempotent(
    tmp_path, already_hardcut
):
    import json

    import asyncpg

    from vestry.infrastructure.runtime_store.runtime_persistence_hardcut import (
        apply_runtime_persistence_hardcut,
    )

    postgres = EmbeddedPostgres(tmp_path / "home", preferred_port=38703)
    try:
        runtime = postgres.ensure_running()
        postgres.ensure_database(runtime, "vestry_rag")
        conn = await asyncpg.connect(runtime.dsn("vestry_rag"))
        try:
            await conn.execute("""
                CREATE TABLE rag_intent_tool_executions (
                    id integer PRIMARY KEY, user_id text, session_id text,
                    run_id text, tool_name text, arguments_hash text,
                    read_only boolean, output jsonb, provider_turn bigint);
                CREATE TABLE rag_intent_tool_execution_attempts (
                    id integer PRIMARY KEY, read_only boolean, tool_name text,
                    arguments_hash text, provider_turn bigint, semantic_key text);
                CREATE TABLE chat_run_events (id integer PRIMARY KEY, event jsonb);
                CREATE TABLE rag_tool_continuations (
                    id integer PRIMARY KEY, snapshot jsonb, status text,
                    version integer, updated_at timestamptz);
            """)
            outcome = {
                "kind": "vestry_tool_outcome",
                "schema_version": 1,
                "outcome_kind": "publication_suppressed",
                "publication_state": "suppressed",
                "response_action": "stop",
                "error_code": "suppressed",
                "output": {"amount": "42.25"},
            }
            await conn.execute(
                "INSERT INTO rag_intent_tool_executions VALUES (1, 'u', 's', 'r', 'write', 'hash', false, $1::jsonb, 1), (2, 'u', 's', 'r', 'write', 'hash', false, $1::jsonb, 2)",
                json.dumps(outcome),
            )
            await conn.execute(
                "INSERT INTO rag_intent_tool_execution_attempts VALUES (1, false, 'write', 'hash', 1, 'write:hash'), (2, true, 'read', 'hash', 2, 'read:hash')"
            )
            await conn.execute(
                "INSERT INTO chat_run_events VALUES (1, $1::jsonb)",
                json.dumps(
                    {
                        "event": "tool_result",
                        "status": "success",
                        "output": {"amount": "42.25"},
                    }
                ),
            )
            await conn.execute(
                "INSERT INTO rag_tool_continuations VALUES (1, $1::jsonb, 'pending', 7, now())",
                json.dumps({"steps": [outcome]}),
            )
            if already_hardcut:
                # Repair installations where the first migration succeeded but
                # persisted identities that disagree with the runtime owner.
                await conn.execute("""
                    UPDATE rag_intent_tool_executions SET arguments_hash='other-hash' WHERE id=2;
                    ALTER TABLE rag_intent_tool_executions ADD COLUMN semantic_key text;
                    UPDATE rag_intent_tool_executions SET semantic_key=tool_name || ':' || arguments_hash;
                    ALTER TABLE rag_intent_tool_executions ADD COLUMN execution_mode text;
                    UPDATE rag_intent_tool_executions SET execution_mode='external_write';
                    ALTER TABLE rag_intent_tool_executions DROP COLUMN read_only;
                    CREATE UNIQUE INDEX idx_intent_mutating_execution_once ON rag_intent_tool_executions (user_id,session_id,run_id,tool_name,semantic_key) WHERE execution_mode <> 'read';
                    ALTER TABLE rag_intent_tool_execution_attempts ADD COLUMN execution_mode text;
                    UPDATE rag_intent_tool_execution_attempts SET execution_mode=CASE WHEN read_only THEN 'read' ELSE 'external_write' END;
                    ALTER TABLE rag_intent_tool_execution_attempts DROP COLUMN read_only;
                """)
            await apply_runtime_persistence_hardcut(conn)
            with pytest.raises(asyncpg.UniqueViolationError):
                await conn.execute(
                    "INSERT INTO rag_intent_tool_executions (id,user_id,session_id,run_id,tool_name,arguments_hash,output,provider_turn,semantic_key,execution_mode) SELECT 3, user_id, session_id, run_id, tool_name, arguments_hash, output, provider_turn, semantic_key, execution_mode FROM rag_intent_tool_executions WHERE id=1"
                )
            row = await conn.fetchrow(
                "SELECT * FROM rag_intent_tool_executions WHERE id=1"
            )
            assert row["execution_mode"] == "external_write"
            assert row["semantic_key"] == "write:turn:1:arguments:hash"
            assert (
                await conn.fetchval(
                    "SELECT semantic_key FROM rag_intent_tool_executions WHERE id=2"
                )
                == f"write:turn:2:arguments:{'other-hash' if already_hardcut else 'hash'}"
            )
            assert (
                await conn.fetchval(
                    "SELECT semantic_key FROM rag_intent_tool_execution_attempts WHERE id=1"
                )
                == row["semantic_key"]
            )
            assert "read_only" not in row
            upgraded = json.loads(row["output"])
            assert upgraded["schema_version"] == 2
            assert upgraded["output"] == {"amount": "42.25"}
            assert upgraded["outcome_kind"] == "succeeded"
            assert "publication_state" not in upgraded
            assert (
                await conn.fetchval(
                    "SELECT event #>> '{outcome,schema_version}' FROM chat_run_events"
                )
                == "2"
            )
            assert [
                r["execution_mode"]
                for r in await conn.fetch(
                    "SELECT * FROM rag_intent_tool_execution_attempts ORDER BY id"
                )
            ] == ["external_write", "read"]
            before = await conn.fetchrow(
                "SELECT * FROM rag_tool_continuations WHERE id=1"
            )
            assert before["version"] == 8
            await apply_runtime_persistence_hardcut(conn)
            assert (
                await conn.fetchrow("SELECT * FROM rag_tool_continuations WHERE id=1")
                == before
            )
            assert (
                await conn.fetchval("SELECT count(*) FROM rag_intent_tool_executions")
                == 2
            )
        finally:
            await conn.close()
    finally:
        postgres.stop()


def test_release_bootstrap_seeds_independent_atomic_ledgers(tmp_path):
    bootstrap = ROOT / "desktop/resources/backend/ledger-bootstrap.sql"
    if not bootstrap.is_file():
        backend = tmp_path / "backend"
        backend.mkdir()
        for source in ("alembic", "alembic.ini"):
            (backend / source).symlink_to(ROOT / source)
        subprocess.run(
            [
                sys.executable,
                ROOT / "desktop/scripts/compile-ledger-bootstrap.py",
                backend,
                tmp_path,
            ],
            env={**os.environ, "PYTHONPATH": str(ROOT)},
            check=True,
        )
        bootstrap = backend / "ledger-bootstrap.sql"

    head = ScriptDirectory(str(ROOT / "alembic")).get_current_head()
    previously_allocated = set()
    for install in ("first_install", "second_install"):
        postgres = EmbeddedPostgres(tmp_path / install, preferred_port=38704)
        try:
            runtime = postgres.ensure_running()
            db = "vestry_ledger"
            assert postgres.ensure_database(runtime, db)
            postgres.ensure_extension(runtime, db, "pg_trgm")
            if install == "first_install":
                broken = tmp_path / "broken.sql"
                broken.write_bytes(bootstrap.read_bytes() + b"\nSELECT 1 / 0;\n")
                with pytest.raises(subprocess.CalledProcessError):
                    postgres.install_ledger_bootstrap(runtime, db, broken)
                assert (
                    postgres.execute_sql(
                        runtime, db, "SELECT to_regclass('ledgers') IS NULL"
                    ).strip()
                    == "t"
                )

            postgres.install_ledger_bootstrap(runtime, db, bootstrap)
            assert not postgres.ensure_database(runtime, db)
            assert (
                postgres.execute_sql(
                    runtime, db, "SELECT version_num FROM alembic_version"
                ).strip()
                == head
            )
            assert (
                postgres.execute_sql(
                    runtime,
                    db,
                    """
                SELECT pg_has_role(current_user, 'vestry_credit_runtime', 'MEMBER')
                  AND has_table_privilege(
                    'vestry_credit_runtime', 'ai_usage_events', 'INSERT')
                  AND NOT has_table_privilege(
                    'vestry_credit_runtime', 'ai_usage_events', 'DELETE')
            """,
                ).strip()
                == "t"
            )
            ids = set(
                postgres.execute_sql(
                    runtime,
                    db,
                    """
                SELECT id FROM ledgers
                UNION ALL
                SELECT f.id FROM fx_rates f JOIN fx_publications p USING (ledger_id)
                JOIN ledgers l ON l.id = f.ledger_id
            """,
                ).splitlines()
            )
            assert len(ids) == 12
            assert ids.isdisjoint(previously_allocated)
            previously_allocated.update(ids)
        finally:
            postgres.stop()
