from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.routers import piggy_banks


def _piggy_bank_app() -> FastAPI:
    app = FastAPI()
    app.include_router(piggy_banks.router, prefix="/piggy-banks")
    return app


def test_create_piggy_bank_returns_400_for_invalid_target_currency(monkeypatch) -> None:
    class _Repo:
        async def create(self, **_kwargs):
            raise ValueError("target_currency must match funding account currency")

    monkeypatch.setattr(piggy_banks, "_get_repository", lambda: _Repo(), raising=False)
    client = TestClient(_piggy_bank_app())

    response = client.post(
        "/piggy-banks",
        json={
            "name": "Japan Trip",
            "account_id": "account-hkd",
            "target_amount": 5000,
            "target_currency": "JPY",
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "target_currency must match funding account currency"


def test_update_piggy_bank_returns_400_for_invalid_target_currency(monkeypatch) -> None:
    class _Repo:
        async def update(self, **_kwargs):
            raise ValueError("target_currency must match funding account currency")

    monkeypatch.setattr(piggy_banks, "_get_repository", lambda: _Repo(), raising=False)
    client = TestClient(_piggy_bank_app())

    response = client.put(
        "/piggy-banks/pig-1",
        json={"target_currency": "JPY"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "target_currency must match funding account currency"
