from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_financial_snapshot_preserves_explicit_zero_liquid_assets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.quant import analytics

    class _Repo:
        async def get_monthly_cashflow(self, *, window):
            _ = window
            return [
                {
                    "period": "2026-07",
                    "income": 20_000.0,
                    "expense": 10_000.0,
                    "net": 10_000.0,
                }
            ]

        async def get_net_worth(self, *, avg_monthly_expense: float):
            _ = avg_monthly_expense
            return {
                "total_assets": 1_000_000.0,
                "total_liabilities": 0.0,
                "net_worth": 1_000_000.0,
                "reporting_currency": "HKD",
                "financial_structure": {"liquid_assets": 0.0},
            }

    monkeypatch.setattr(analytics, "LedgerAnalyticsRepository", _Repo)

    snapshot = await analytics.get_financial_snapshot(months=1)

    assert snapshot["liquid_assets"] == 0.0


def test_liquidity_read_preserves_explicit_zero() -> None:
    from vestry.agents.quant.analytics import extract_liquid_assets_from_net_worth

    liquid_assets = extract_liquid_assets_from_net_worth(
        {
            "total_assets": 1_000_000.0,
            "financial_structure": {"liquid_assets": 0.0},
        }
    )

    assert liquid_assets == 0.0


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"total_assets": 1_000_000},
        {"total_assets": 1_000_000, "financial_structure": {"liquid_assets": None}},
    ],
)
def test_missing_liquidity_never_becomes_total_assets_or_zero(payload) -> None:
    from vestry.agents.quant.analytics import extract_liquid_assets_from_net_worth

    assert extract_liquid_assets_from_net_worth(payload) is None


@pytest.mark.parametrize(
    "positions, expected",
    [
        ([], "0"),
        ([("100", True), ("300", False)], "100"),
        ([("100", False)], "0"),
        ([("100", True), ("0", None), ("-50", None)], "100"),
        ([("100", True), ("1", None)], None),
    ],
)
def test_liquidity_total_requires_only_positive_asset_classification(
    positions, expected
):
    from decimal import Decimal

    from vestry.domain.financial_metrics import liquid_asset_total

    result = liquid_asset_total((Decimal(amount), flag) for amount, flag in positions)
    assert result == (Decimal(expected) if expected is not None else None)


def test_unclassified_assets_have_no_emergency_coverage_or_safe_runway():
    from vestry.agents.quant.engines.cashflow import CashFlowEngine
    from vestry.agents.quant.engines.models import RunwayState
    from vestry.domain.financial_metrics import LiquidityCoverage, MetricAvailability

    coverage = LiquidityCoverage.calculate(
        liquid_assets=None, average_monthly_expense=100
    )
    assert coverage.state is MetricAvailability.UNAVAILABLE
    assert coverage.months is None
    assert coverage.to_dict()["liquid_assets"] is None
    for income in (0, 200):
        runway = CashFlowEngine().project_runway(
            liquid_assets=None,
            monthly_income=income,
            monthly_expense=100,
        )
        assert runway.base_scenario_state is RunwayState.UNAVAILABLE
        assert runway.status == "UNAVAILABLE"


@pytest.mark.asyncio
async def test_unclassified_spending_simulation_does_not_report_healthy(monkeypatch):
    from unittest.mock import AsyncMock

    from vestry.agents.quant import agent as agent_module, analytics
    from vestry.domain.health import DataHealthStatus
    from vestry.orchestrator.models import QuantDirectives

    monkeypatch.setattr(
        agent_module, "detect_primary_currency", AsyncMock(return_value="HKD")
    )
    monkeypatch.setattr(
        analytics,
        "get_financial_snapshot",
        AsyncMock(
            return_value={
                "liquid_assets": None,
                "reporting_currency": "HKD",
            }
        ),
    )
    agent = agent_module.QuantAgent()
    report, health = await agent._simulation_with_health(
        QuantDirectives(
            analysis_mode="simulation",
            simulation_params={"amount": 100, "currency": "HKD"},
        )
    )
    assert report.simulation.liquid_assets_pre is None
    assert report.simulation.liquid_assets_post is None
    assert report.risk_assessment is None
    assert health.status is DataHealthStatus.UNAVAILABLE
    assert "unclassified" in report.metrics["error"].lower()
