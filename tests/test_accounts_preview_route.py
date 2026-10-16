from __future__ import annotations

from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies.ledger import get_account_repository
from vestry.presentation.routers import accounts


def _accounts_app() -> FastAPI:
    app = FastAPI()
    app.include_router(accounts.router, prefix="/accounts")
    app.dependency_overrides[accounts.get_current_user] = lambda: object()
    return app


def test_account_preview_route_returns_account_and_recent_transactions() -> None:
    class _Repo:
        async def get_account_preview(self, account_id: str):
            assert account_id == "acc-1"
            return {
                "account": {
                    "id": "acc-1",
                    "name": "HSBC One",
                    "type": "asset",
                    "currency_code": "HKD",
                    "current_balance": 1200.5,
                    "account_role": "asset",
                    "include_net_worth": True,
                    "notes": None,
                    "card_network": "generic",
                    "credit_card": None,
                },
                "recent_transactions": [
                    {
                        "id": "tx-1",
                        "transaction_type": "expense",
                        "amount": 42.0,
                        "currency": "HKD",
                        "transaction_date": "2026-04-30",
                        "description": "Coffee",
                        "source_account_id": "acc-1",
                        "source_account": "HSBC One",
                        "destination_account_id": None,
                        "destination_account": "",
                    }
                ],
            }

    app = _accounts_app()
    app.dependency_overrides[get_account_repository] = lambda: _Repo()
    client = TestClient(app)

    response = client.get(
        "/accounts/acc-1/preview",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["account"]["name"] == "HSBC One"
    assert body["recent_transactions"][0]["description"] == "Coffee"


def test_account_preview_route_returns_404_for_missing_account() -> None:
    class _Repo:
        async def get_account_preview(self, account_id: str):
            del account_id
            return None

    app = _accounts_app()
    app.dependency_overrides[get_account_repository] = lambda: _Repo()
    client = TestClient(app)

    response = client.get(
        "/accounts/missing/preview",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 404


def test_account_detail_reads_archived_account_without_restoring_it() -> None:
    class _Repo:
        async def get_account_by_id(self, account_id: str, *, archived=False):
            assert account_id == "archived-card"
            # Detail reads both archive states; list filtering stays separate.
            if archived is not None:
                return None
            return {
                "id": account_id,
                "name": "Visa Gold",
                "type": "credit_card",
                "currency_code": "HKD",
                "current_balance": -1200,
                "include_net_worth": True,
                "archived_at": datetime(2026, 10, 17, tzinfo=UTC),
            }

    app = _accounts_app()
    app.dependency_overrides[get_account_repository] = lambda: _Repo()
    response = TestClient(app).get("/accounts/archived-card")
    assert response.status_code == 200
    assert response.json()["archived_at"] is not None
    assert response.json()["current_balance"] == -1200


def test_account_detail_still_returns_404_for_missing_or_foreign_account() -> None:
    class _Repo:
        async def get_account_by_id(self, account_id: str, *, archived=False):
            del account_id, archived
            return None

    app = _accounts_app()
    app.dependency_overrides[get_account_repository] = lambda: _Repo()
    assert TestClient(app).get("/accounts/missing").status_code == 404
