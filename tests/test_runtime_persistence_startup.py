"""Startup trusts a versioned atomic migration receipt, not repeated history scans."""
from contextlib import asynccontextmanager

import pytest

from vestry.infrastructure.runtime_store.runtime_persistence_hardcut import (
    MIGRATION_NAME,
    apply_runtime_persistence_hardcut,
    runtime_persistence_hardcut_sql,
    verify_runtime_persistence_hardcut,
)


class Connection:
    def __init__(self, *, complete):
        self.complete = complete
        self.calls = []
        self.transactions = 0

    @asynccontextmanager
    async def transaction(self):
        self.transactions += 1
        yield

    async def execute(self, query, *args, **kwargs):
        self.calls.append((query, args, kwargs))
        if "core" not in query and "create or replace function" in query:
            self.complete = True
        return "OK"

    async def fetchval(self, query, *args):
        self.calls.append((query, args, {}))
        if "to_regclass" in query:
            return "vestry_runtime_persistence_migrations"
        if "FROM information_schema.columns" in query:
            return False
        if query == "SHOW statement_timeout":
            return "0"
        assert args == (MIGRATION_NAME,)
        return self.complete


@pytest.mark.asyncio
async def test_completed_startup_never_reads_or_rewrites_history():
    conn = Connection(complete=True)
    await apply_runtime_persistence_hardcut(conn)
    await verify_runtime_persistence_hardcut(conn)
    assert conn.transactions == 1
    sql = "\n".join(q for q, _, _ in conn.calls)
    assert "chat_run_events" not in sql
    assert "chat_protocol_records" not in sql
    assert "UPDATE" not in sql.upper()
    assert "pg_advisory_xact_lock" in sql


@pytest.mark.asyncio
async def test_missing_v3_runs_once_with_migration_budget_and_restores_timeout():
    conn = Connection(complete=False)
    await apply_runtime_persistence_hardcut(conn)
    migration_calls = [c for c in conn.calls if "create or replace function" in c[0]]
    assert len(migration_calls) == 1
    assert migration_calls[0][2] == {"timeout": 660}
    timeout_calls = [c for c in conn.calls if "set_config" in c[0]]
    assert [c[1] for c in timeout_calls] == [("600s",), ("0",)]
    await apply_runtime_persistence_hardcut(conn)
    assert len([c for c in conn.calls if "create or replace function" in c[0]]) == 1


def test_new_receipt_is_after_data_repair_and_assertions():
    sql = runtime_persistence_hardcut_sql()
    marker = sql.rindex("('20261013-runtime-persistence-hardcut-v3')")
    assert sql.index("raise exception 'RAG runtime persistence retains") < marker
    assert "for replay in" in sql
    assert "from chat_protocol_records as sidecar" not in sql
    assert "completion.source_key = replay.completion_source_key" in sql
    assert "completion.source_sequence = replay.source_sequence" in sql
