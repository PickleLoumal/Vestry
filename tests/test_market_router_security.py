from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.routers import market


def _market_client() -> TestClient:
    app = FastAPI()
    app.include_router(market.router)
    return TestClient(app)


def test_single_quote_rejects_invalid_symbol_before_yfinance() -> None:
    client = _market_client()

    response = client.get("/market/quote/%3Cscript%3E")

    assert response.status_code == 422


def test_multiple_quotes_rejects_unbounded_batch_before_yfinance() -> None:
    client = _market_client()

    response = client.post(
        "/market/quotes",
        json=[{"symbol": f"T{i}", "label": f"Ticker {i}"} for i in range(13)],
    )

    assert response.status_code == 422
    assert "maximum is 12" in response.json()["detail"]
