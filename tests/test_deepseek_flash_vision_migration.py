from __future__ import annotations

import pytest

from vestry.infrastructure.runtime_store.deepseek_flash_vision_migration import (
    deepseek_flash_vision_hardcut_sql,
    migrate_deepseek_flash_vision,
)


class _Transaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


class _Connection:
    def __init__(self, *, applied: bool = False) -> None:
        self.applied = applied
        self.commands: list[tuple[str, tuple[object, ...]]] = []

    def transaction(self) -> _Transaction:
        return _Transaction()

    async def execute(
        self,
        query: str,
        *args: object,
        timeout: float | None = None,
    ) -> str:
        del timeout
        self.commands.append((query, args))
        return "OK"

    async def fetchval(self, _query: str, *_args: object) -> bool:
        return self.applied


class _ConnectionContext:
    def __init__(self, conn: _Connection) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Connection:
        return self.conn

    async def __aexit__(self, *_args: object) -> None:
        return None


class _Memory:
    def __init__(self, conn: _Connection) -> None:
        self.conn = conn

    def _connection(self) -> _ConnectionContext:
        return _ConnectionContext(self.conn)


def test_hardcut_rewrites_only_mutable_selection_surfaces() -> None:
    sql = deepseek_flash_vision_hardcut_sql()

    assert "deepseek-v4-flash-vision-exp" in sql
    assert "UPDATE chat_thread_metadata" in sql
    assert "UPDATE rag_user_model_preferences" in sql
    assert "WHERE status IN ('active', 'paused')" in sql
    assert "WHERE status = 'queued'" in sql
    assert "rag_intent_checkpoints" not in sql
    assert "rag_tool_continuations" not in sql
    assert "chat_run_events" not in sql


@pytest.mark.asyncio
async def test_local_hardcut_is_marker_guarded() -> None:
    first = _Connection()
    assert await migrate_deepseek_flash_vision(_Memory(first)) is True  # type: ignore[arg-type]
    assert any(
        "deepseek_flash_vision_config" in query for query, _args in first.commands
    )
    assert any(
        "INSERT INTO chat_schema_migrations" in query for query, _args in first.commands
    )

    repeated = _Connection(applied=True)
    assert await migrate_deepseek_flash_vision(_Memory(repeated)) is False  # type: ignore[arg-type]
    assert not any(
        "deepseek_flash_vision_config" in query for query, _args in repeated.commands
    )
