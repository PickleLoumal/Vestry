from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies.ledger import get_account_repository
from vestry.presentation.routers import accounts


def _accounts_app() -> FastAPI:
    app = FastAPI()
    app.include_router(accounts.router, prefix="/accounts")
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
                    "subtype": "checking",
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
