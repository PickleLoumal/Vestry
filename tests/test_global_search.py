from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.application.services.global_search import GlobalSearchService
from vestry.infrastructure.runtime_store.global_search import (
    RuntimeGlobalSearchRepository,
)
from vestry.memories import wiki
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


async def test_rag_global_search_uses_user_visible_automation_title(tmp_path) -> None:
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

    repository = RuntimeGlobalSearchRepository(  # type: ignore[arg-type]
        _Memory(), user_id="user-1", knowledge_root=tmp_path
    )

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
        "unavailable_entities": ["chat_session", "memory"],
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
    assert result["unavailable_entities"] == ["chat_session", "memory"]


class _EmptyRuntime:
    @asynccontextmanager
    async def _connection(self):
        yield self

    async def fetch(self, *_args):
        return []


def _write_topic(
    root,
    *,
    title="挪威极光之旅",
    summary="15% 储蓄率目标",
    body="旅行规划",
    group="projects",
    aliases=None,
    page_id=None,
):
    return wiki.save_page(
        root,
        wiki.WikiWrite(
            title=title, summary=summary, body=body, group=group, aliases=aliases or []
        ),
        page_id,
    )


async def test_global_memory_search_matches_current_titles_aliases_summary_and_body(
    tmp_path,
):
    page = _write_topic(tmp_path, aliases=["NORWAY"], body="冬季观测北极光。")
    (tmp_path / "memory_summary.md").write_text("错误旧姓名与旧总画像")
    repository = RuntimeGlobalSearchRepository(
        _EmptyRuntime(), user_id="actor", knowledge_root=tmp_path
    )
    for query in ["挪威", "norway", "15%", "北极光", "norway 15%", "  NORWAY  "]:
        result = await repository.search(query, limit_per_entity=3)
        assert len(result) == 1
        assert result[0]["entity"] == "memory"
        assert result[0]["id"] == page.id
        assert result[0]["title"] == page.title
        assert result[0]["subtitle"] == page.summary
    assert not await repository.search("错误旧姓名", limit_per_entity=3)
    assert not await repository.search("norway 不存在", limit_per_entity=3)


async def test_global_memory_search_ranks_title_matches_and_limits_recent_topics(
    tmp_path,
):
    _write_topic(
        tmp_path, title="其他计划", body="挪威极光之旅", summary="后来创建的主题"
    )
    target = _write_topic(tmp_path)
    _write_topic(tmp_path, title="旅行预算", body="挪威极光之旅")
    repository = RuntimeGlobalSearchRepository(
        _EmptyRuntime(), user_id="actor", knowledge_root=tmp_path
    )
    result = await repository.search("挪威极光之旅", limit_per_entity=1)
    assert [item["id"] for item in result] == [target.id]
    recent = await repository.search("", limit_per_entity=2)
    assert len(recent) == 2
    assert recent[0]["updated_at"] >= recent[1]["updated_at"]


async def test_global_memory_search_immediately_reflects_correction_move_and_forget(
    tmp_path,
):
    page = _write_topic(tmp_path, title="搜索测试主题", body="海蓝47")
    repository = RuntimeGlobalSearchRepository(
        _EmptyRuntime(), user_id="actor", knowledge_root=tmp_path
    )
    assert (await repository.search("海蓝47", limit_per_entity=3))[0]["id"] == page.id
    corrected = _write_topic(tmp_path, title=page.title, body="琥珀47", page_id=page.id)
    assert not await repository.search("海蓝47", limit_per_entity=3)
    assert (await repository.search("琥珀47", limit_per_entity=3))[0][
        "id"
    ] == corrected.id
    moved = _write_topic(
        tmp_path,
        title=page.title,
        body="琥珀47",
        group="travel-plans",
        page_id=corrected.id,
    )
    assert (await repository.search("琥珀47", limit_per_entity=3))[0]["id"] == moved.id
    assert moved.id.startswith("travel-plans/")
    wiki.delete_page(tmp_path, moved.id)
    assert not await repository.search("琥珀47", limit_per_entity=3)
    assert not await repository.search("", limit_per_entity=3)


def test_global_search_route_uses_the_authenticated_users_canonical_wiki(
    monkeypatch, tmp_path
):
    page = _write_topic(tmp_path)
    owners = []

    def files(actor):
        owners.append(actor)
        return SimpleNamespace(root=tmp_path)

    class _Ledger:
        def __init__(self, **_kwargs):
            pass

        async def search(self, *_args, **_kwargs):
            return []

    monkeypatch.setattr(search, "get_memories", lambda: SimpleNamespace(files=files))
    monkeypatch.setattr(search, "LedgerGlobalSearchRepository", _Ledger)
    app = _search_app()
    app.dependency_overrides[get_runtime_store] = _EmptyRuntime
    response = TestClient(app).get("/search/global", params={"q": " 挪威 "})
    assert response.status_code == 200
    result = response.json()
    assert result["query"] == "挪威"
    assert result["groups"][0]["items"][0]["id"] == page.id
    assert result["groups"][0]["entity"] == "memory"
    assert owners == [_current_user().actor]
