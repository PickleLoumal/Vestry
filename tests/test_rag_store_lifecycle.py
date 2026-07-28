from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

from vestry.infrastructure.rag.store import RagStore


class _FreshRagConnection:
    def __init__(self) -> None:
        self.documents_table_exists = False
        self.executed: list[str] = []

    async def execute(self, statement: str) -> None:
        self.executed.append(statement)
        if "CREATE TABLE IF NOT EXISTS rag_documents" in statement:
            self.documents_table_exists = True

    async def fetchrow(self, statement: str, *_args: object) -> dict[str, int]:
        if "FROM rag_documents" in statement and not self.documents_table_exists:
            raise RuntimeError('relation "rag_documents" does not exist')
        return {"cnt": 0}


class _FreshRagPool:
    def __init__(self, connection: _FreshRagConnection) -> None:
        self.connection = connection

    @asynccontextmanager
    async def acquire(self):
        yield self.connection


@pytest.mark.asyncio
async def test_first_public_read_bootstraps_fresh_local_rag_schema() -> None:
    connection = _FreshRagConnection()
    store = object.__new__(RagStore)
    store._pool = _FreshRagPool(connection)
    store._embedding_dim = 1024
    store._schema_bootstrap_enabled = True
    store._table_ensured = False
    store._schema_bootstrap_lock = asyncio.Lock()

    assert await store.count() == 0
    assert connection.documents_table_exists is True


@pytest.mark.asyncio
async def test_cloud_rag_read_does_not_attempt_schema_ddl() -> None:
    connection = _FreshRagConnection()
    connection.documents_table_exists = True
    store = object.__new__(RagStore)
    store._pool = _FreshRagPool(connection)
    store._embedding_dim = 1024
    store._schema_bootstrap_enabled = False
    store._table_ensured = False
    store._schema_bootstrap_lock = asyncio.Lock()

    assert await store.count() == 0
    assert connection.executed == []
