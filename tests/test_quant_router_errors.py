from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_quant_agent
from vestry.presentation.routers import quant


def _current_user() -> CurrentUser:
    return CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        username="test-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )


def _quant_app(agent: object) -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[get_current_user] = _current_user
    app.dependency_overrides[get_quant_agent] = lambda: agent
    app.include_router(quant.router, prefix="/quant")
    return app


def test_deepscan_does_not_expose_internal_exception_details() -> None:
    secret = "postgresql://ledger-user:secret@ledger.internal/vestry"

    class _FailingAgent:
        async def perform_deep_scan(self, **_kwargs: object) -> None:
            raise RuntimeError(secret)

    response = TestClient(_quant_app(_FailingAgent())).post("/quant/deepscan")

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to run quant deep scan"}
    assert secret not in response.text


def test_category_matrix_does_not_expose_internal_exception_details(
    monkeypatch,
) -> None:
    secret = "relation private_ledger_entries does not exist"

    class _FailingRepository:
        def __init__(self, *, owner_user_id: str) -> None:
            self.owner_user_id = owner_user_id

        async def get_category_month_matrix(self, **_kwargs: object) -> None:
            raise RuntimeError(secret)

    monkeypatch.setattr(quant, "LedgerAnalyticsRepository", _FailingRepository)

    response = TestClient(_quant_app(object())).get("/quant/category-matrix")

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to fetch category matrix"}
    assert secret not in response.text
