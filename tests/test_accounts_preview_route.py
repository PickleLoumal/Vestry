from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.routers import accounts


def _accounts_app() -> FastAPI:
    app = FastAPI()
    app.include_router(accounts.router, prefix="/accounts")
    return app


def test_account_preview_route_returns_account_and_recent_transactions(monkeypatch) -> None:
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

    monkeypatch.setattr(accounts, "_get_repo", lambda: _Repo())
    client = TestClient(_accounts_app())

    response = client.get(
        "/accounts/acc-1/preview",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["account"]["name"] == "HSBC One"
    assert body["recent_transactions"][0]["description"] == "Coffee"


def test_account_preview_route_returns_404_for_missing_account(monkeypatch) -> None:
    class _Repo:
        async def get_account_preview(self, account_id: str):
            return None

    monkeypatch.setattr(accounts, "_get_repo", lambda: _Repo())
    client = TestClient(_accounts_app())

    response = client.get(
        "/accounts/missing/preview",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 404
