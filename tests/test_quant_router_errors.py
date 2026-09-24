from __future__ import annotations

from datetime import date
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.agents.quant.overview_period import (
    OverviewFlowBucket,
    OverviewMetricComparison,
    OverviewPeriodSeries,
    OverviewPositionPoint,
)
from vestry.domain.financial_metrics import MetricAvailability
from vestry.ledger.repositories.fx import MissingFxRatesError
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


def test_deepscan_maps_missing_fx_rates_to_the_canonical_http_error() -> None:
    class _MissingFxAgent:
        async def perform_deep_scan(self, **_kwargs: object) -> None:
            raise MissingFxRatesError([{"from": "USD", "to": "HKD"}])

    response = TestClient(_quant_app(_MissingFxAgent())).post("/quant/deepscan")

    assert response.status_code == 424
    assert response.json() == {
        "detail": {
            "code": "missing_fx_rates",
            "missing_fx_rates": [{"from": "USD", "to": "HKD"}],
        }
    }


def test_category_matrix_does_not_expose_internal_exception_details(
    monkeypatch,
) -> None:
    secret = "relation private_ledger_entries does not exist"

    class _FailingRepository:
        def __init__(self, *, owner_user_id: str, market_data_provider: object) -> None:
            del owner_user_id, market_data_provider

        async def get_category_month_matrix(self, **_kwargs: object) -> None:
            raise RuntimeError(secret)

    monkeypatch.setattr(quant, "LedgerAnalyticsRepository", _FailingRepository)

    response = TestClient(_quant_app(object())).get("/quant/category-matrix")

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to fetch category matrix"}
    assert secret not in response.text


def test_overview_period_does_not_expose_internal_exception_details(
    monkeypatch,
) -> None:
    secret = "private ledger position query failed"

    class _FailingReader:
        def __init__(self, _repository: object) -> None:
            pass

        async def read(self, **_kwargs: object) -> None:
            raise RuntimeError(secret)

    monkeypatch.setattr(quant, "QuantOverviewPeriodReader", _FailingReader)

    response = TestClient(_quant_app(object())).get(
        "/quant/overview-period",
        params={"start_date": "2026-04-30", "end_date": "2026-07-30"},
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to fetch Overview period"}
    assert secret not in response.text


@pytest.mark.parametrize("failure_source", ["position", "cashflow"])
def test_overview_period_does_not_expose_repository_value_errors(
    monkeypatch, failure_source: str
) -> None:
    secret = "private ledger record in invalid upstream payload"

    class _FailingRepository:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def get_position_series(self, **_kwargs: object) -> dict:
            if failure_source == "position":
                raise ValueError(secret)
            return {}

        async def get_cashflow_period(self, **_kwargs: object) -> dict:
            if failure_source == "cashflow":
                raise ValueError(secret)
            return {}

    monkeypatch.setattr(quant, "LedgerAnalyticsRepository", _FailingRepository)

    response = TestClient(_quant_app(object())).get(
        "/quant/overview-period",
        params={"start_date": "2026-07-01", "end_date": "2026-07-30"},
    )

    assert secret not in response.text
    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to fetch Overview period"}


@pytest.mark.parametrize(
    ("start_date", "end_date", "detail"),
    [
        ("2026-07-30", "2026-04-30", "end_date must be on or after start_date"),
        ("2000-01-01", "2026-07-30", "Overview period cannot exceed 3660 days"),
    ],
)
def test_overview_period_preserves_public_range_errors(
    monkeypatch, start_date: str, end_date: str, detail: str
) -> None:
    # Invalid ranges must be rejected by the real reader before repository I/O.
    monkeypatch.setattr(quant, "LedgerAnalyticsRepository", lambda **_kwargs: object())

    response = TestClient(_quant_app(object())).get(
        "/quant/overview-period",
        params={"start_date": start_date, "end_date": end_date},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": detail}


def test_overview_period_maps_missing_fx_rates_to_the_canonical_http_error(
    monkeypatch,
) -> None:
    class _MissingFxReader:
        def __init__(self, _repository: object) -> None:
            pass

        async def read(self, **_kwargs: object) -> None:
            raise MissingFxRatesError([{"from": "USD", "to": "HKD"}])

    monkeypatch.setattr(quant, "QuantOverviewPeriodReader", _MissingFxReader)

    response = TestClient(_quant_app(object())).get(
        "/quant/overview-period",
        params={"start_date": "2026-07-01", "end_date": "2026-07-30"},
    )

    assert response.status_code == 424
    assert response.json() == {
        "detail": {
            "code": "missing_fx_rates",
            "missing_fx_rates": [{"from": "USD", "to": "HKD"}],
        }
    }


def test_overview_period_serializes_immutable_reader_series(monkeypatch) -> None:
    comparison = OverviewMetricComparison(
        current=93_144.81,
        baseline=81_348.14,
        absolute_change=11_796.67,
        percentage_change=14.5,
        percentage_state=MetricAvailability.AVAILABLE,
        percentage_unavailable_reason=None,
        basis="range_start",
    )
    series = OverviewPeriodSeries(
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 30),
        previous_start_date=date(2026, 6, 1),
        previous_end_date=date(2026, 6, 30),
        reporting_currency="HKD",
        position_granularity="day",
        flow_granularity="day",
        positions=(
            OverviewPositionPoint(
                date=date(2026, 7, 1),
                net_worth=81_348.14,
                liquid_assets=93_808.01,
            ),
            OverviewPositionPoint(
                date=date(2026, 7, 30),
                net_worth=93_144.81,
                liquid_assets=102_269.60,
            ),
        ),
        flows=(
            OverviewFlowBucket(
                start_date=date(2026, 7, 1),
                end_date=date(2026, 7, 1),
                income=0,
                expense=1_148.40,
                is_partial=False,
            ),
        ),
        net_worth=comparison,
        liquid_assets=comparison,
        income=comparison,
        expense=comparison,
    )

    class _Reader:
        def __init__(self, _repository: object) -> None:
            pass

        async def read(self, **_kwargs: object) -> OverviewPeriodSeries:
            return series

    monkeypatch.setattr(quant, "QuantOverviewPeriodReader", _Reader)

    response = TestClient(_quant_app(object())).get(
        "/quant/overview-period",
        params={"start_date": "2026-07-01", "end_date": "2026-07-30"},
    )

    assert response.status_code == 200
    assert response.json()["positions"][0] == {
        "date": "2026-07-01",
        "net_worth": 81_348.14,
        "liquid_assets": 93_808.01,
    }
