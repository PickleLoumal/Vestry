from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

import asyncpg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.config import get_settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.presentation.dependencies import (
    CurrentUser,
    get_analysis_service,
    get_current_user,
)
from vestry.presentation.routers import agents


async def _memory_service_or_skip() -> MemoryService:
    dsn = get_settings().rag_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    service = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=False,
    )
    await service.initialize()
    return service


@pytest.mark.asyncio
async def test_session_pin_update_is_owner_guarded_and_returns_state() -> None:
    calls: list[tuple[str, tuple[Any, ...]]] = []
    executed: list[tuple[str, tuple[Any, ...]]] = []
    updated_at = datetime(2026, 7, 14, tzinfo=timezone.utc)

    class Connection:
        def transaction(self) -> Any:
            @asynccontextmanager
            async def transaction_context() -> Any:
                yield

            return transaction_context()

        async def execute(self, query: str, *args: Any) -> str:
            executed.append((query, args))
            return "INSERT 0 1"

        async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
            calls.append((query, args))
            return {
                "session_id": "session-1",
                "is_pinned": True,
                "archived_at": None,
                "updated_at": updated_at,
            }

    memory = MemoryService(use_voyage_embeddings=False)

    @asynccontextmanager
    async def connection() -> Any:
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    state = await memory.update_session_organization(
        "session-1",
        user_id="user-1",
        is_pinned=True,
    )

    assert state == {
        "session_id": "session-1",
        "is_pinned": True,
        "archived_at": None,
        "updated_at": updated_at,
    }
    assert len(calls) == 1
    assert len(executed) == 1
    legacy_insert_sql, legacy_insert_args = executed[0]
    assert "INSERT INTO rag_session_meta" in legacy_insert_sql
    assert "WHERE session_id = $1 AND user_id = $2" in legacy_insert_sql
    assert legacy_insert_args == ("session-1", "user-1")
    sql, args = calls[0]
    assert "WHERE session_id = $1 AND user_id = $2" in sql
    assert args == ("session-1", "user-1", True, None)


@pytest.mark.asyncio
async def test_memory_schema_installs_session_organization_columns() -> None:
    executed: list[str] = []

    class Connection:
        async def fetchval(self, query: str, *_args: Any) -> bool | str:
            if "current_schema()" in query:
                return "public"
            return False

        async def execute(self, query: str, *_args: Any) -> str:
            executed.append(query)
            return "OK"

    memory = MemoryService(use_voyage_embeddings=False)

    await memory._create_table_if_needed(Connection())  # type: ignore[arg-type]

    schema_sql = "\n".join(executed)
    assert (
        "ADD COLUMN IF NOT EXISTS is_pinned BOOLEAN NOT NULL DEFAULT FALSE"
        in schema_sql
    )
    assert "ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ" in schema_sql
    assert 'UPDATE "public".rag_intent_tool_executions' in schema_sql


@pytest.mark.asyncio
async def test_archived_session_summaries_return_organization_state() -> None:
    calls: list[tuple[str, tuple[Any, ...]]] = []
    archived_at = datetime(2026, 7, 14, 1, 30, tzinfo=timezone.utc)

    class Connection:
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            calls.append((query, args))
            return [
                {
                    "session_id": "archived-session",
                    "last_activity_at": datetime(2026, 7, 13, tzinfo=timezone.utc),
                    "title": "Archived plan",
                    "title_status": "ready",
                    "title_source": "manual",
                    "title_error": None,
                    "title_updated_at": None,
                    "proposal_kinds": [],
                    "source_kind": None,
                    "automation_id": None,
                    "automation_name": None,
                    "automation_run_id": None,
                    "automation_attempt_id": None,
                    "is_processing": False,
                    "automation_deleted": False,
                    "is_pinned": False,
                    "archived_at": archived_at,
                }
            ]

    memory = MemoryService(use_voyage_embeddings=False)

    @asynccontextmanager
    async def connection() -> Any:
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    summaries = await memory.get_session_summaries(
        user_id="user-1",
        archived=True,
    )

    assert summaries[0]["is_pinned"] is False
    assert summaries[0]["archived_at"] == archived_at.isoformat()
    assert calls[0][1][0:3] == (100, "user-1", True)


def test_session_organization_route_updates_the_authenticated_owners_session() -> None:
    class Analysis:
        async def update_session_organization(
            self,
            session_id: str,
            *,
            user_id: str,
            is_pinned: bool | None = None,
            is_archived: bool | None = None,
        ) -> dict[str, Any] | None:
            assert session_id == "session-1"
            assert user_id == "user-1"
            assert is_pinned is True
            assert is_archived is None
            return {
                "session_id": session_id,
                "is_pinned": True,
                "archived_at": None,
            }

    app = FastAPI()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id="user-1",  # type: ignore[arg-type]
        username="user-1",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_analysis_service] = lambda: Analysis()
    app.include_router(agents.router, prefix="/agents")

    response = TestClient(app).put(
        "/agents/sessions/session-1/organization",
        headers={"Authorization": "Bearer user-1"},
        json={"is_pinned": True},
    )

    assert response.status_code == 200
    assert response.json() == {
        "session_id": "session-1",
        "is_pinned": True,
        "is_archived": False,
        "archived_at": None,
    }


@pytest.mark.asyncio
async def test_archive_unpins_and_restore_returns_to_active_unpinned() -> None:
    memory = await _memory_service_or_skip()
    suffix = uuid.uuid4().hex
    user_id = f"organization-user-{suffix}"
    session_id = f"organization-session-{suffix}"

    try:
        await memory.register_session(
            session_id,
            user_id=user_id,
            title="Organization test",
        )

        pinned = await memory.update_session_organization(
            session_id,
            user_id=user_id,
            is_pinned=True,
        )
        assert pinned is not None
        assert pinned["is_pinned"] is True

        active_archive_noop = await memory.update_session_organization(
            session_id,
            user_id=user_id,
            is_archived=False,
        )
        assert active_archive_noop is not None
        assert active_archive_noop["is_pinned"] is True

        archived = await memory.update_session_organization(
            session_id,
            user_id=user_id,
            is_archived=True,
        )
        assert archived is not None
        assert archived["is_pinned"] is False
        assert archived["archived_at"] is not None
        assert session_id not in {
            row["session_id"]
            for row in await memory.get_session_summaries(user_id=user_id)
        }
        assert session_id in {
            row["session_id"]
            for row in await memory.get_session_summaries(
                user_id=user_id,
                archived=True,
            )
        }

        restored = await memory.update_session_organization(
            session_id,
            user_id=user_id,
            is_pinned=True,
            is_archived=False,
        )
        assert restored is not None
        assert restored["is_pinned"] is False
        assert restored["archived_at"] is None
        active_rows = await memory.get_session_summaries(user_id=user_id)
        restored_row = next(
            row for row in active_rows if row["session_id"] == session_id
        )
        assert restored_row["is_pinned"] is False
        assert restored_row["archived_at"] is None

        assert (
            await memory.update_session_organization(
                session_id,
                user_id="different-user",
                is_pinned=True,
            )
            is None
        )
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_session_meta WHERE session_id = $1 AND user_id = $2",
                session_id,
                user_id,
            )
        await memory.close()
