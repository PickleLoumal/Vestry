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
            "RAG_DB_LOCAL_DSN": runtime.dsn("vestry_rag"),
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
        assert sql("SELECT version_num FROM alembic_version") == ScriptDirectory(
            str(ROOT / "alembic")
        ).get_current_head()
        assert sql("SELECT is_liquid FROM accounts ORDER BY id") == "t\nf\nt"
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
