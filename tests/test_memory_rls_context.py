from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.ledger.tenancy import set_ledger_owner_user_id


class _AcquireContext:
    def __init__(self, conn) -> None:
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


class _FakePool:
    def __init__(self, conn) -> None:
        self._conn = conn

    def acquire(self):
        return _AcquireContext(self._conn)


class _FakeConnection:
    def __init__(self) -> None:
        self.executed: list[tuple[str, tuple[object, ...]]] = []

    async def execute(self, query: str, *args) -> None:
        self.executed.append((query, args))

    def transaction(self, **_kwargs):
        return _AcquireContext(self)


def _query_mentions(query: str, text: str) -> bool:
    return " ".join(query.split()).lower().find(text.lower()) >= 0


@pytest.mark.asyncio
async def test_memory_connection_sets_transaction_local_rls_user_context() -> None:
    conn = _FakeConnection()
    service = RuntimeStore()
    service._pool = _FakePool(conn)
    service._table_ensured = True
    service._runtime_persistence_hardcut_ensured = True
    set_ledger_owner_user_id("auth-user-1")

    async with service._connection() as yielded:
        assert yielded is conn

    assert (
        "SELECT set_config('app.responses_loop_version', $1, true), "
        "set_config('app.current_user_id', $2, true)",
        ("17", "auth-user-1"),
    ) in conn.executed


@pytest.mark.asyncio
async def test_hosted_runtime_requires_writer_migration_before_readiness():
    service = RuntimeStore()
    service._schema_bootstrap_enabled = False
    connection = AsyncMock()
    connection.fetchval.return_value = False
    with pytest.raises(RuntimeError, match="writer-capability migration"):
        await service._migrate_runtime_data(connection)


@pytest.mark.asyncio
async def test_memory_connection_can_skip_runtime_schema_bootstrap(monkeypatch) -> None:
    conn = _FakeConnection()
    service = RuntimeStore()
    service._pool = _FakePool(conn)
    service._table_ensured = False
    service._runtime_persistence_hardcut_ensured = True
    create_table = AsyncMock()
    monkeypatch.setattr(service, "_create_table_if_needed", create_table)
    monkeypatch.setattr(service, "_migrate_runtime_data", AsyncMock())
    service._schema_bootstrap_enabled = False
    set_ledger_owner_user_id(None)

    async with service._connection() as yielded:
        assert yielded is conn

    create_table.assert_not_awaited()
    assert service._table_ensured is True


@pytest.mark.asyncio
async def test_memory_connection_runs_schema_bootstrap_once_under_concurrency(
    monkeypatch,
) -> None:
    conn = _FakeConnection()
    service = RuntimeStore()
    service._pool = _FakePool(conn)
    service._runtime_persistence_hardcut_ensured = True
    bootstrap_calls = 0

    async def create_table(_conn) -> None:
        nonlocal bootstrap_calls
        bootstrap_calls += 1
        await asyncio.sleep(0.01)

    monkeypatch.setattr(service, "_create_table_if_needed", create_table)
    monkeypatch.setattr(service, "_migrate_runtime_data", AsyncMock())
    from vestry.infrastructure.runtime_store import chat_hardcut_migration

    migrate = AsyncMock()
    monkeypatch.setattr(chat_hardcut_migration, "migrate_chat_schema", migrate)
    set_ledger_owner_user_id(None)

    async def acquire_connection() -> None:
        async with service._connection():
            pass

    await asyncio.gather(*(acquire_connection() for _ in range(8)))

    assert bootstrap_calls == 1
    migrate.assert_awaited_once_with(conn)
    assert service._table_ensured is True
