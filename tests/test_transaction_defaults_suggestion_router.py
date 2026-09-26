from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers import transactions
from vestry.presentation.schemas.transactions import (
    TransactionDefaultsSuggestionResponse,
)


@pytest.fixture(autouse=True)
def _isolate_actor_provider_credentials(monkeypatch) -> None:
    async def _load_credentials(_actor: str) -> dict[str, str]:
        return {}

    monkeypatch.setattr(
        transactions,
        "load_actor_provider_credentials",
        _load_credentials,
    )


def _transactions_app() -> FastAPI:
    app = FastAPI()
    app.include_router(transactions.router, prefix="/transactions")
    app.dependency_overrides[transactions.get_model_preferences_repository] = (
        lambda: EMPTY_MODEL_PREFERENCES_REPOSITORY
    )
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=True,
    )
    return app


def _suggestion_payload() -> dict[str, object]:
    top_account = {
        "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "name": "HSBC One",
        "count": 3,
        "score": 0.92,
    }
    top_category = {
        "id": "bbbbbbbb-cccc-dddd-eeee-ffffffffffff",
        "name": "Dining",
        "path": "Food / Dining",
        "count": 2,
        "score": 0.84,
    }
    return {
        "summary": "Ledger habit: 3/3 similar rows used account HSBC One.",
        "confidence": "high",
        "top_account_confidence": "high",
        "top_category_confidence": "medium",
        "match_count": 3,
        "match_basis": "jev_choice",
        "top_account": top_account,
        "top_category": top_category,
        "top_accounts": [top_account],
        "top_categories": [top_category],
        "suggested_tags": ["Daily Expenses"],
        "suggested_title": "Lunch",
        "title_confidence": "medium",
        "recent_matches": [
            {
                "transaction_id": "transaction-1",
                "description": "Lunch",
                "amount": "128.00",
                "currency": "HKD",
                "date": "2026-07-15",
                "source_account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                "source_account": "HSBC One",
                "category_id": "bbbbbbbb-cccc-dddd-eeee-ffffffffffff",
                "category_path": "Food / Dining",
                "score": 0.92,
                "matched_terms": ["lunch"],
            }
        ],
        "matched_transaction_ids": [
            "transaction-1",
            "transaction-2",
            "transaction-3",
        ],
        "description_signal": "Lunch",
        "match_strategy": "jev_choice",
        "overall_score": 0.92,
        "top_account_score": 0.92,
        "top_category_score": 0.84,
        "matched_terms": ["lunch"],
        "candidate_source": "model_canonical",
        "tag_confidence": "high",
        "ledger_id": "ledger-1",
        "as_of": "2026-08-13",
        "scope_fingerprint": "a" * 64,
        "source_revision": "b" * 64,
    }


def test_suggest_defaults_returns_validated_bookkeeping_defaults(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    class _DefaultsService:
        async def suggest(self, **kwargs: object) -> dict[str, object]:
            captured.update(kwargs)
            return _suggestion_payload()

    monkeypatch.setattr(
        transactions,
        "_get_defaults_service",
        lambda: _DefaultsService(),
        raising=False,
    )
    client = TestClient(_transactions_app())

    response = client.post(
        "/transactions/suggest-defaults",
        json={"query": "Lunch", "amount": "128.00", "transaction_type": "expense"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert captured == {
        "query": "Lunch",
        "amount": Decimal("128.00"),
        "transaction_type": "expense",
    }
    body = response.json()
    assert body["top_account"]["id"] == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    assert body["top_category"]["path"] == "Food / Dining"
    assert body["recent_matches"][0]["amount"] == "128.00"
    assert body["recent_matches"][0]["transaction_id"] == "transaction-1"
    assert body["matched_transaction_ids"] == [
        "transaction-1",
        "transaction-2",
        "transaction-3",
    ]
    assert body["match_strategy"] == "jev_choice"
    assert body["candidate_source"] == "model_canonical"
    assert body["ledger_id"] == "ledger-1"


def test_suggest_defaults_allows_omitting_amount(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class _DefaultsService:
        async def suggest(self, **kwargs: object) -> dict[str, object]:
            captured.update(kwargs)
            return {
                "summary": "No similar recent transactions.",
                "confidence": "none",
                "top_account_confidence": "none",
                "top_category_confidence": "none",
                "match_count": 0,
                "match_basis": "none",
                "top_account": None,
                "top_category": None,
                "top_accounts": [],
                "top_categories": [],
                "suggested_tags": [],
                "suggested_title": None,
                "title_confidence": "none",
                "recent_matches": [],
                "matched_transaction_ids": [],
                "description_signal": "Transfer",
                "match_strategy": "none",
                "overall_score": None,
                "top_account_score": None,
                "top_category_score": None,
                "matched_terms": [],
                "candidate_source": "none",
                "tag_confidence": "none",
                "ledger_id": "ledger-1",
                "as_of": "2026-08-13",
                "scope_fingerprint": "a" * 64,
                "source_revision": "b" * 64,
            }

    monkeypatch.setattr(
        transactions,
        "_get_defaults_service",
        lambda: _DefaultsService(),
    )
    client = TestClient(_transactions_app())

    response = client.post(
        "/transactions/suggest-defaults",
        json={"query": "Transfer", "transaction_type": "transfer"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert captured["amount"] is None
    assert response.json()["top_account"] is None


def test_suggest_defaults_response_rejects_unknown_confidence() -> None:
    payload = _suggestion_payload()
    payload["confidence"] = "certain"

    with pytest.raises(ValidationError):
        TransactionDefaultsSuggestionResponse.model_validate(payload)


@pytest.mark.parametrize(
    ("params", "expected_field"),
    [
        ({"query": "Lunch", "amount": "0", "transaction_type": "expense"}, "amount"),
        (
            {"query": "Lunch", "transaction_type": "investment"},
            "transaction_type",
        ),
    ],
)
def test_suggest_defaults_rejects_invalid_query_parameters(
    params: dict[str, str],
    expected_field: str,
) -> None:
    client = TestClient(_transactions_app())

    response = client.post(
        "/transactions/suggest-defaults",
        json=params,
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 422
    assert any(
        error["loc"][-1] == expected_field for error in response.json()["detail"]
    )


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (ValueError("bad suggestion input"), 400),
        (RuntimeError("ledger unavailable"), 502),
    ],
)
def test_suggest_defaults_maps_service_errors(
    monkeypatch,
    error: Exception,
    expected_status: int,
) -> None:
    class _DefaultsService:
        async def suggest(self, **_kwargs: object) -> dict[str, object]:
            raise error

    monkeypatch.setattr(
        transactions,
        "_get_defaults_service",
        lambda: _DefaultsService(),
    )
    client = TestClient(_transactions_app())

    response = client.post(
        "/transactions/suggest-defaults",
        json={"query": "Lunch", "transaction_type": "expense"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == expected_status
    assert response.json()["detail"] == str(error)


def test_suggestions_returns_one_json_result_without_partial_updates(
    monkeypatch,
) -> None:
    class _DefaultsService:
        async def suggest(self, **kwargs):
            assert "on_update" not in kwargs
            return _suggestion_payload()

    monkeypatch.setattr(
        transactions, "_get_defaults_service", lambda: _DefaultsService()
    )
    response = TestClient(_transactions_app()).post(
        "/transactions/suggest-defaults",
        json={"query": "地铁", "transaction_type": "expense"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json()["top_account"]["name"] == "HSBC One"


@pytest.mark.asyncio
async def test_browser_disconnect_cancels_provider_request(monkeypatch):
    import asyncio
    import json

    entered, cancelled = asyncio.Event(), asyncio.Event()

    class Service:
        async def suggest(self, **_kwargs):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

    monkeypatch.setattr(transactions, "_get_defaults_service", Service)
    delivered = False

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {
                "type": "http.request",
                "body": json.dumps(
                    {"query": "coffee", "transaction_type": "expense"}
                ).encode(),
                "more_body": False,
            }
        await entered.wait()
        return {"type": "http.disconnect"}

    messages = []

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/transactions/suggest-defaults",
        "raw_path": b"/transactions/suggest-defaults",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", b"application/json")],
        "client": ("test", 123),
        "server": ("test", 80),
    }
    await asyncio.wait_for(_transactions_app()(scope, receive, send), timeout=2)
    assert cancelled.is_set()
    assert messages[0]["status"] == 499
