"""High-value invariants for the canonical financial engines."""

from __future__ import annotations

import pytest

from vestry.agents.quant.engines.cashflow import CashFlowEngine
from vestry.agents.quant.engines.models import RunwayState


def test_income_stable_runway_uses_typed_non_depleting_state() -> None:
    projection = CashFlowEngine().project_runway(
        liquid_assets=100_000,
        monthly_burn=0,
        monthly_expense=5_000,
        monthly_income=8_000,
    )

    assert projection.base_scenario_months is None
    assert projection.base_scenario_state is RunwayState.NOT_DEPLETING
    assert projection.status == "SAFE"


def test_income_stable_runway_is_finite_when_net_cash_flow_is_negative() -> None:
    projection = CashFlowEngine().project_runway(
        liquid_assets=120_000,
        monthly_burn=10_000,
        monthly_expense=15_000,
        monthly_income=5_000,
    )

    assert projection.base_scenario_months == pytest.approx(12.0)
    assert projection.base_scenario_state is RunwayState.FINITE
    assert projection.status == "SAFE"


def test_discrete_expense_keeps_emergency_and_net_burn_metrics_separate() -> None:
    result = CashFlowEngine().simulate_discrete_expense(
        current_liquid_assets=100_000,
        monthly_burn=5_000,
        monthly_expense=10_000,
        expense_amount=1_000,
        expense_currency="USD",
        reporting_currency="HKD",
        fx_rate=7.8,
        safety_margin_pct=0.05,
    )

    assert result["expense_reporting_amount"] == 7_800
    assert result["expense_buffered_reporting_amount"] == 8_190
    assert result["liquid_assets_post"] == 91_810
    assert result["emergency_coverage_post_months"] == pytest.approx(9.2)
    assert result["net_burn_runway_post_months"] == pytest.approx(18.4)
    assert result["emergency_coverage_post_state"] == "finite"
    assert result["net_burn_runway_post_state"] == "finite"
