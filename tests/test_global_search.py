from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.application.services.global_search import GlobalSearchService
from vestry.infrastructure.runtime_store.global_search import RagGlobalSearchRepository
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
    get_runtime_store,
)
from vestry.presentation.routers import search


def _current_user() -> CurrentUser:
    return CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        username="test-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )


def _search_app() -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[get_current_user] = _current_user
    app.dependency_overrides[get_runtime_store] = lambda: None
    app.include_router(search.router, prefix="/search")
    return app


def _goal_result() -> dict[str, object]:
    return {
        "entity": "goal",
        "id": "goal-1",
        "title": "Emergency fund",
        "subtitle": "Active · Critical",
        "updated_at": datetime(2026, 7, 30, tzinfo=UTC),
        "score": 0.92,
    }


async def test_rag_global_search_uses_user_visible_automation_title() -> None:
    session_id = (
        "automation:00000000-0000-0000-0000-000000000010:"
        "run:00000000-0000-0000-0000-000000000020:attempt:1"
    )
    stored_title = "CFO daily monitor · 2026-07-30 21:00 HKT · Attempt 1"

    class _Connection:
        async def fetch(
            self,
            _sql: str,
            query: str,
            user_id: str,
            limit_per_entity: int,
        ) -> list[dict[str, object]]:
            assert query == ""
            assert user_id == "user-1"
            assert limit_per_entity == 3
            return [
                {
                    "entity": "chat_session",
                    "id": session_id,
                    "title": stored_title,
                    "subtitle": None,
                    "changed_at": datetime(2026, 7, 30, 13, 0, tzinfo=UTC),
                    "rank": 0,
                }
            ]

    class _Memory:
        @asynccontextmanager
        async def _connection(self):
            yield _Connection()

        async def get_session_titles_for_ids(
            self,
            session_ids: list[str],
            *,
            user_id: str,
        ) -> dict[str, str]:
            assert session_ids == [session_id]
            assert user_id == "user-1"
            return {session_id: "CFO daily monitor"}

    repository = RagGlobalSearchRepository(_Memory(), user_id="user-1")  # type: ignore[arg-type]

    result = await repository.search("", limit_per_entity=3)

    assert result[0]["title"] == "CFO daily monitor"


def test_global_search_route_returns_one_grouped_contract(monkeypatch) -> None:
    class _LedgerRepository:
        def __init__(self, *, market_data_provider, owner_user_id):
            assert owner_user_id == _current_user().actor
            assert market_data_provider is not None

        async def search(
            self,
            _query: str,
            *,
            limit_per_entity: int,
        ) -> list[dict[str, object]]:
            assert limit_per_entity == 5
            return [_goal_result()]

    monkeypatch.setattr(search, "LedgerGlobalSearchRepository", _LedgerRepository)

    response = TestClient(_search_app()).get(
        "/search/global",
        params={"q": "emergency"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "query": "emergency",
        "groups": [
            {
                "entity": "goal",
                "items": [
                    {
                        "entity": "goal",
                        "id": "goal-1",
                        "title": "Emergency fund",
                        "subtitle": "Active · Critical",
                        "updated_at": "2026-07-30T00:00:00Z",
                        "score": 0.92,
                    }
                ],
            }
        ],
        "unavailable_entities": ["chat_session", "memory", "dream"],
    }


def test_global_search_returns_recent_content_without_a_query(monkeypatch) -> None:
    class _LedgerRepository:
        def __init__(self, *, market_data_provider, owner_user_id):
            assert owner_user_id == _current_user().actor
            assert market_data_provider is not None

        async def search(
            self,
            query: str,
            *,
            limit_per_entity: int,
        ) -> list[dict[str, object]]:
            assert query == ""
            assert limit_per_entity == 5
            return [_goal_result()]

    monkeypatch.setattr(search, "LedgerGlobalSearchRepository", _LedgerRepository)

    response = TestClient(_search_app()).get(
        "/search/global",
    )

    assert response.status_code == 200
    assert response.json()["query"] == ""
    assert response.json()["groups"][0]["items"][0]["title"] == "Emergency fund"


def test_global_search_does_not_expose_repository_errors(monkeypatch) -> None:
    secret = "postgresql://ledger-user:secret@ledger.internal/vestry"

    class _FailingLedgerRepository:
        def __init__(self, *, market_data_provider, owner_user_id):
            assert owner_user_id == _current_user().actor
            assert market_data_provider is not None

        async def search(
            self,
            _query: str,
            *,
            limit_per_entity: int,
        ) -> list[dict[str, object]]:
            assert limit_per_entity == 5
            raise RuntimeError(secret)

    monkeypatch.setattr(
        search,
        "LedgerGlobalSearchRepository",
        _FailingLedgerRepository,
    )

    response = TestClient(_search_app()).get(
        "/search/global",
        params={"q": "anything"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Search is temporarily unavailable"}
    assert secret not in response.text


async def test_global_search_keeps_ledger_results_when_memory_is_unavailable() -> None:
    class _LedgerRepository:
        async def search(
            self,
            _query: str,
            *,
            limit_per_entity: int,
        ) -> list[dict[str, object]]:
            assert limit_per_entity == 5
            return [_goal_result()]

    class _FailingMemoryRepository:
        async def search(
            self,
            _query: str,
            *,
            limit_per_entity: int,
        ) -> list[dict[str, object]]:
            assert limit_per_entity == 5
            raise RuntimeError("RAG database unavailable")

    result = await GlobalSearchService(
        ledger_repository=_LedgerRepository(),
        memory_repository=_FailingMemoryRepository(),
    ).search("emergency", limit_per_entity=5)

    assert result["groups"] == [{"entity": "goal", "items": [_goal_result()]}]
    assert result["unavailable_entities"] == ["chat_session", "memory", "dream"]
