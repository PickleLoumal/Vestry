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


def test_quant_agent_preserves_explicit_zero_liquid_assets() -> None:
    from vestry.agents.quant.agent import QuantAgent

    liquid_assets = QuantAgent()._extract_liquid_assets_from_net_worth(
        {
            "total_assets": 1_000_000.0,
            "financial_structure": {"liquid_assets": 0.0},
        }
    )

    assert liquid_assets == 0.0
