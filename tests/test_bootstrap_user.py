from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from vestry.cli import bootstrap_user

AUTOMATION_TABLES = (
    "automations",
    "automation_runs",
    "automation_run_attempts",
)
RUNTIME_TABLES = (
    "rag_conversations",
    "rag_session_meta",
    "rag_interaction_feedback",
)


@pytest.mark.asyncio
@pytest.mark.parametrize("automation_schema", ["absent", "memory", "shadowed"])
async def test_adoption_targets_canonical_automation_tables(
    monkeypatch: pytest.MonkeyPatch, automation_schema: str
) -> None:
    # Execute the adoption UPDATE statements offline. SQLite supports both
    # schema-qualified tables and the $1/$2 parameters used by this boundary.
    # This does not emulate PostgreSQL RLS, triggers, or its full runtime schema.
    db = sqlite3.connect(":memory:")
    db.execute("ATTACH DATABASE ':memory:' AS memory")
    legacy = "legacy'owner"
    monkeypatch.setattr(
        bootstrap_user, "settings", SimpleNamespace(default_user_id=legacy)
    )

    def seed(table: str) -> None:
        db.execute(f"CREATE TABLE {table} (id INTEGER, user_id TEXT)")
        db.executemany(
            f"INSERT INTO {table} VALUES (?, ?)",
            [(1, legacy), (2, "other-owner"), (3, None)],
        )

    for table in RUNTIME_TABLES:
        seed(table)
    if automation_schema != "absent":
        for table in AUTOMATION_TABLES:
            seed(f"memory.{table}")
            if automation_schema == "shadowed":
                seed(table)
    db.commit()

    class Connection:
        async def execute(self, query: str, *args: object) -> None:
            db.execute(query, args)

        async def fetchval(self, query: str, table: str) -> str | None:
            assert query == "SELECT to_regclass($1)"
            # Model the normal PostgreSQL search_path excluding memory.
            schema, _, name = table.rpartition(".")
            schema = schema or "main"
            exists = db.execute(
                f"SELECT 1 FROM {schema}.sqlite_master WHERE name = ?", (name,)
            ).fetchone()
            return table if exists else None

        @asynccontextmanager
        async def transaction(self):
            with db:
                yield

    class Memory:
        @asynccontextmanager
        async def _connection(self):
            yield Connection()

    def owners(table: str) -> list[str | None]:
        return [
            row[0] for row in db.execute(f"SELECT user_id FROM {table} ORDER BY id")
        ]

    try:
        await bootstrap_user._adopt_rag_data(Memory(), user_id="new-owner")

        for table in RUNTIME_TABLES:
            assert owners(table) == ["new-owner", "other-owner", "new-owner"]
        if automation_schema != "absent":
            for table in AUTOMATION_TABLES:
                assert owners(f"memory.{table}") == ["new-owner", "other-owner", None]
                if automation_schema == "shadowed":
                    assert owners(table) == [legacy, "other-owner", None]
    finally:
        db.close()
