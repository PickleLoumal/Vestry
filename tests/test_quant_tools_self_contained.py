"""Unit tests for ledger-backed auto-resolution in quant tool impls."""

from __future__ import annotations

from types import SimpleNamespace

import pytest


class _StubSqlRepo:
    def __init__(self) -> None:
        self.cashflow_calls: list[int] = []

    async def get_monthly_cashflow(self, months: int = 6):
        self.cashflow_calls.append(months)
        return [
            {"period": "2026-01", "income": 10_000.0, "expense": 6_000.0, "net": 4_000.0},
            {"period": "2026-02", "income": 10_000.0, "expense": 6_800.0, "net": 3_200.0},
        ]

    async def get_net_worth(self, avg_monthly_expense: float = 0.0):
        return {
            "net_worth": 500_000.0,
            "total_assets": 600_000.0,
            "total_liabilities": 100_000.0,
            "base_currency": "HKD",
            "financial_structure": {"liquid_assets": 200_000.0},
        }


class _StubCashflowEngine:
    def __init__(self) -> None:
        self.last_kwargs: dict | None = None

    def project_runway(self, **kwargs):
        self.last_kwargs = kwargs
        from vestry.agents.quant.engines.models import RunwayProjection

        return RunwayProjection(
            base_scenario_months=12.0,
            bankruptcy_probability=0.01,
            status="SAFE",
        )


@pytest.mark.asyncio
async def test_cashflow_project_runway_impl_resolves_none_params_from_ledger() -> None:
    from vestry.agents.quant import tools as qt

    agent = SimpleNamespace(sql_repo=_StubSqlRepo(), cashflow_engine=_StubCashflowEngine())

    out = await qt.cashflow_project_runway_impl(agent)
    assert agent.cashflow_engine.last_kwargs is not None
    kw = agent.cashflow_engine.last_kwargs
    assert kw["liquid_assets"] == 200_000.0
    assert kw["monthly_income"] == 10_000.0
    assert kw["monthly_expense"] == 6_400.0
    assert out["base_scenario_months"] == 12.0


@pytest.mark.asyncio
async def test_scoring_burn_stats_impl_auto_series_from_ledger() -> None:
    from vestry.agents.quant import tools as qt

    class _SE:
        def calculate_burn_stats(self, series):
            self.series = series
            return {"mean": 1.0, "median": 1.0, "std": 0.0, "mad": 0.0, "volatility": "low"}

    se = _SE()
    agent = SimpleNamespace(sql_repo=_StubSqlRepo(), scoring_engine=se)

    out = await qt.scoring_burn_stats_impl(agent, burn_series=None, months=6)
    assert se.series == [0.0, 0.0]  # max(-net, 0) for net positive months
    assert out["mean"] == 1.0
