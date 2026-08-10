from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.store import RagStore
from vestry.presentation.dependencies import providers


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


@pytest.mark.asyncio
async def test_memory_service_initialize_eagerly_establishes_its_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered_connection = False
    memory = MemoryService(use_voyage_embeddings=False)
    memory._schema_bootstrap_enabled = False

    @asynccontextmanager
    async def initialized_connection():
        nonlocal entered_connection
        entered_connection = True
        yield object()

    async def ensure_pool() -> None:
        return None

    monkeypatch.setattr(memory, "_ensure_pool", ensure_pool)
    monkeypatch.setattr(memory, "_connection", initialized_connection)

    await memory.initialize()

    assert entered_connection is True


@pytest.mark.asyncio
async def test_required_rag_services_are_initialized_before_readiness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    initialized: list[str] = []

    class Service:
        def __init__(self, name: str) -> None:
            self.name = name

        async def initialize(self) -> None:
            initialized.append(self.name)

    monkeypatch.setattr(providers, "get_memory_service", lambda: Service("memory"))
    monkeypatch.setattr(providers, "get_rag_store", lambda: Service("rag_store"))

    await providers.initialize_required_rag_services()

    assert initialized == ["memory", "rag_store"]


@pytest.mark.asyncio
async def test_runtime_schema_upgrade_keeps_legacy_answer_rows_compatible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class LegacyDataConnection:
        def __init__(self) -> None:
            self.executed: list[str] = []

        async def execute(self, statement: str, *_args: object) -> None:
            self.executed.append(statement)
            normalized = " ".join(statement.split())
            adds_answer_integrity_constraint = (
                "ADD CONSTRAINT rag_conversations_attribution_pair" in normalized
                or "ADD CONSTRAINT rag_memory_short_attribution_pair" in normalized
            )
            if adds_answer_integrity_constraint and "NOT VALID" not in normalized:
                raise RuntimeError(
                    "legacy successful rows do not satisfy the new answer constraint"
                )

        async def fetchval(self, _statement: str) -> str:
            return "public"

    async def ensure_automation_schema(
        _connection: object,
        *,
        memory_table_schema: str,
    ) -> None:
        assert memory_table_schema == "public"

    monkeypatch.setattr(
        "vestry.automation.schema.ensure_automation_schema",
        ensure_automation_schema,
    )
    connection = LegacyDataConnection()
    memory = MemoryService(
        use_voyage_embeddings=False,
        use_tiered_memory=True,
        use_curated_memory=False,
    )

    await memory._create_table_if_needed(connection)  # type: ignore[arg-type]
    await memory._create_tiered_tables_if_needed(connection)  # type: ignore[arg-type]

    answer_constraints = [
        statement
        for statement in connection.executed
        if "ADD CONSTRAINT rag_conversations_attribution_pair" in statement
        or "ADD CONSTRAINT rag_memory_short_attribution_pair" in statement
    ]
    assert len(answer_constraints) == 2
    assert all(statement.count("NOT VALID") == 2 for statement in answer_constraints)
