from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.models import Interaction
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

    def transaction(self):
        return _AcquireContext(self)


def _query_mentions(query: str, text: str) -> bool:
    return " ".join(query.split()).lower().find(text.lower()) >= 0


@pytest.mark.asyncio
async def test_memory_connection_sets_transaction_local_rls_user_context() -> None:
    conn = _FakeConnection()
    service = MemoryService(use_voyage_embeddings=False)
    service._pool = _FakePool(conn)
    service._table_ensured = True
    service._tiered_tables_ensured = True
    set_ledger_owner_user_id("auth-user-1")

    async with service._connection() as yielded:
        assert yielded is conn

    assert (
        "SELECT set_config('app.current_user_id', $1, true)",
        ("auth-user-1",),
    ) in conn.executed


@pytest.mark.asyncio
async def test_memory_connection_can_skip_runtime_schema_bootstrap(monkeypatch) -> None:
    conn = _FakeConnection()
    service = MemoryService(use_voyage_embeddings=False)
    service._pool = _FakePool(conn)
    service._table_ensured = False
    service._tiered_tables_ensured = False
    create_table = AsyncMock()
    create_tiered = AsyncMock()
    monkeypatch.setattr(service, "_create_table_if_needed", create_table)
    monkeypatch.setattr(service, "_create_tiered_tables_if_needed", create_tiered)
    service._schema_bootstrap_enabled = False
    set_ledger_owner_user_id(None)

    async with service._connection() as yielded:
        assert yielded is conn

    create_table.assert_not_awaited()
    create_tiered.assert_not_awaited()
    assert service._table_ensured is True
    assert service._tiered_tables_ensured is True


@pytest.mark.asyncio
async def test_memory_connection_runs_schema_bootstrap_once_under_concurrency(
    monkeypatch,
) -> None:
    conn = _FakeConnection()
    service = MemoryService(
        use_voyage_embeddings=False,
        use_tiered_memory=False,
    )
    service._pool = _FakePool(conn)
    bootstrap_calls = 0

    async def create_table(_conn) -> None:
        nonlocal bootstrap_calls
        bootstrap_calls += 1
        await asyncio.sleep(0.01)

    monkeypatch.setattr(service, "_create_table_if_needed", create_table)
    set_ledger_owner_user_id(None)

    async def acquire_connection() -> None:
        async with service._connection():
            pass

    await asyncio.gather(*(acquire_connection() for _ in range(8)))

    assert bootstrap_calls == 1
    assert service._table_ensured is True


@pytest.mark.asyncio
async def test_tiered_memory_creates_session_owner_before_short_write() -> None:
    conn = _FakeConnection()
    service = MemoryService(use_voyage_embeddings=False, use_tiered_memory=True)
    service._pool = _FakePool(conn)
    service._table_ensured = True
    service._tiered_tables_ensured = True
    set_ledger_owner_user_id("auth-user-1")

    await service.store_interaction_tiered(
        Interaction(
            interaction_id="interaction-1",
            session_id="session-1",
            query="hello",
            response_summary="world",
            success=False,
            interaction_metadata={"user_id": "legacy-user"},
        )
    )

    session_meta_index = next(
        index
        for index, (query, _args) in enumerate(conn.executed)
        if _query_mentions(query, "insert into rag_session_meta")
    )
    short_write_index = next(
        index
        for index, (query, _args) in enumerate(conn.executed)
        if _query_mentions(query, "insert into rag_memory_short")
    )

    assert session_meta_index < short_write_index
    assert conn.executed[session_meta_index][1][:2] == (
        "session-1",
        "auth-user-1",
    )
