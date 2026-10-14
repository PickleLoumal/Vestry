from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from vestry.infrastructure import ai_usage
from vestry.ledger.business_date import actor_timezone_scope
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.presentation.dependencies import get_current_user
from vestry.presentation.routers import ai_usage as routes


@pytest.mark.asyncio
@pytest.mark.parametrize("total_tokens", [0, 123456])
async def test_session_tokens_use_owner_and_session_without_date_window(
    monkeypatch, total_tokens
):
    calls = []

    class Session:
        async def execute(self, statement, params):
            assert get_ledger_owner_user_id() == "owner"
            calls.append((str(statement), params))
            return SimpleNamespace(scalar_one=lambda: total_tokens)

    @asynccontextmanager
    async def session_scope():
        yield Session()

    monkeypatch.setattr(ai_usage, "session_scope", session_scope)
    result = await ai_usage.load_ai_session_token_totals(
        user_id="owner", session_id="session-a"
    )
    assert result == {"total_tokens": total_tokens}
    sql, params = calls[0]
    assert "user_id = :user_id AND session_id = :session_id" in sql
    assert "COALESCE(SUM(total_tokens), 0)" in sql
    assert "created_at" not in sql and "run_id" not in sql
    assert params == {"user_id": "owner", "session_id": "session-a"}


@pytest.mark.asyncio
async def test_session_tokens_endpoint_uses_authenticated_actor(monkeypatch):
    calls = []

    async def load(**kwargs):
        calls.append(kwargs)
        return {"total_tokens": 123456}

    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(actor="owner")
    monkeypatch.setattr(routes, "load_ai_session_token_totals", load)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/ai/usage/sessions/session-a/tokens?user_id=other")
    assert response.status_code == 200
    assert response.json() == {"total_tokens": 123456}
    assert calls == [{"user_id": "owner", "session_id": "session-a"}]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("zone", "day", "start", "end"),
    [
        (
            "Asia/Hong_Kong",
            date(2026, 10, 1),
            datetime(2026, 9, 30, 16, tzinfo=UTC),
            datetime(2026, 10, 1, 16, tzinfo=UTC),
        ),
        (
            "America/New_York",
            date(2026, 11, 1),
            datetime(2026, 11, 1, 4, tzinfo=UTC),
            datetime(2026, 11, 2, 5, tzinfo=UTC),
        ),
    ],
)
async def test_tokens_query_is_owner_scoped_and_uses_inclusive_local_dates(
    monkeypatch, zone, day, start, end
):
    calls = []

    class Session:
        async def execute(self, statement, params):
            assert get_ledger_owner_user_id() == "owner"
            calls.append((str(statement), params))
            return SimpleNamespace(scalar_one=lambda: 123)

    @asynccontextmanager
    async def session_scope():
        yield Session()

    monkeypatch.setattr(ai_usage, "session_scope", session_scope)
    with actor_timezone_scope(zone):
        result = await ai_usage.load_ai_token_totals(
            user_id="owner", start_date=day, end_date=day
        )
    assert result == {
        "start_date": day.isoformat(),
        "end_date": day.isoformat(),
        "timezone": zone,
        "total_tokens": 123,
    }
    assert len(calls) == 1
    sql, params = calls[0]
    assert "JOIN" not in sql and "GROUP BY" not in sql
    assert "COALESCE(SUM(total_tokens), 0)" in sql
    assert params == {"user_id": "owner", "start": start, "end": end}


@pytest.mark.asyncio
async def test_tokens_endpoint_keeps_the_small_typed_contract_and_actor(monkeypatch):
    calls = []

    async def load(**kwargs):
        calls.append(kwargs)
        return {
            "start_date": "2026-10-01",
            "end_date": "2026-10-13",
            "timezone": "Asia/Hong_Kong",
            "total_tokens": 0,
        }

    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(actor="owner")
    monkeypatch.setattr(routes, "load_ai_token_totals", load)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/ai/usage/tokens?start_date=2026-10-01&end_date=2026-10-13"
        )
        assert response.status_code == 200
        assert response.json() == {
            "monthly_token_limit": 2_000_000_000,
            "start_date": "2026-10-01",
            "end_date": "2026-10-13",
            "timezone": "Asia/Hong_Kong",
            "total_tokens": 0,
        }
        invalid = await client.get(
            "/ai/usage/tokens?start_date=bad&end_date=2026-10-13"
        )
        assert invalid.status_code == 422
    assert calls == [
        {
            "user_id": "owner",
            "start_date": date(2026, 10, 1),
            "end_date": date(2026, 10, 13),
        }
    ]
