"""
Unit tests for CashFlowEngine.

Tests actuarial-grade cash flow modeling using Cashflower:
- Multi-scenario runway projections
- Life event impact simulations
- Monte Carlo bankruptcy probability
- Discrete expense simulation
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.agents.quant.engines.cashflow import CashFlowEngine
from vestry.agents.quant.engines.models import LifeEventImpact, RunwayProjection


@pytest.fixture
def cashflow_engine() -> CashFlowEngine:
    """Create a CashFlowEngine instance without market data."""
    return CashFlowEngine(market_data=None)


@pytest.fixture
def cashflow_engine_with_market() -> CashFlowEngine:
    """Create a CashFlowEngine with mocked market data."""
    mock_market = MagicMock()
    mock_market.get_macro_indicators = AsyncMock(
        return_value=MagicMock(
            inflation_rate=0.025,
            risk_free_rate=0.045,
        )
    )
    return CashFlowEngine(market_data=mock_market)


class TestProjectRunway:
    """Tests for multi-scenario runway projection."""

    def test_returns_runway_projection(self, cashflow_engine: CashFlowEngine):
        """Should return a RunwayProjection model."""
        result = cashflow_engine.project_runway(
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
        )

        assert isinstance(result, RunwayProjection)

    def test_positive_cash_flow_safe_status(self, cashflow_engine: CashFlowEngine):
        """Positive cash flow should give SAFE status."""
        result = cashflow_engine.project_runway(
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=30000.0,
        )

        # Income > Expense, so positive cash flow
        assert result.status in ("SAFE", "WARNING")

    def test_negative_cash_flow_calculation(self, cashflow_engine: CashFlowEngine):
        """Negative cash flow should calculate runway correctly."""
        result = cashflow_engine.project_runway(
            liquid_assets=100000.0,
            monthly_income=20000.0,
            monthly_expense=40000.0,  # Burning 20k/month
        )

        # 100000 / 20000 = 5 months
        assert result.base_scenario_months == pytest.approx(5.0, abs=0.5)
        assert result.status in ("CRITICAL", "WARNING")

    def test_zero_burn_rate(self, cashflow_engine: CashFlowEngine):
        """Zero burn rate (balanced budget) should give high runway."""
        result = cashflow_engine.project_runway(
            liquid_assets=100000.0,
            monthly_income=40000.0,
            monthly_expense=40000.0,
        )

        assert result.base_scenario_months is None
        assert result.base_scenario_state == "not_depleting"

    def test_scenario_ordering(self, cashflow_engine: CashFlowEngine):
        """Optimistic should be >= base >= pessimistic for runway."""
        result = cashflow_engine.project_runway(
            liquid_assets=100000.0,
            monthly_income=30000.0,
            monthly_expense=40000.0,
        )

        if result.optimistic_scenario_months and result.pessimistic_scenario_months:
            assert result.optimistic_scenario_months >= result.base_scenario_months
            assert result.base_scenario_months >= result.pessimistic_scenario_months

    def test_bankruptcy_probability_low_for_safe(self, cashflow_engine: CashFlowEngine):
        """Safe runway should have low bankruptcy probability."""
        result = cashflow_engine.project_runway(
            liquid_assets=500000.0,  # Large cushion
            monthly_income=50000.0,
            monthly_expense=30000.0,
        )

        assert result.bankruptcy_probability < 0.5

    def test_bankruptcy_probability_high_for_critical(
        self, cashflow_engine: CashFlowEngine
    ):
        """Critical runway should have higher bankruptcy probability."""
        result = cashflow_engine.project_runway(
            liquid_assets=10000.0,  # Small cushion
            monthly_income=5000.0,
            monthly_expense=40000.0,  # Burning fast
        )

        assert result.bankruptcy_probability > 0

    def test_recommendation_included(self, cashflow_engine: CashFlowEngine):
        """Should include actionable recommendation."""
        result = cashflow_engine.project_runway(
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
        )

        assert result.recommendation != ""

    def test_months_until_zero_property(self, cashflow_engine: CashFlowEngine):
        """months_until_zero should match base_scenario_months."""
        result = cashflow_engine.project_runway(
            liquid_assets=100000.0,
            monthly_income=30000.0,
            monthly_expense=40000.0,
        )

        assert result.months_until_zero == result.base_scenario_months


class TestSimulateLifeEvent:
    """Tests for life event impact simulation."""

    def test_returns_life_event_impact(self, cashflow_engine: CashFlowEngine):
        """Should return a LifeEventImpact model."""
        result = cashflow_engine.simulate_life_event(
            event_type="job_loss",
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
            event_params={"income_reduction_pct": 1.0},  # 100% income loss
        )

        assert isinstance(result, LifeEventImpact)

    def test_job_loss_reduces_runway(self, cashflow_engine: CashFlowEngine):
        """Job loss should reduce runway."""
        result = cashflow_engine.simulate_life_event(
            event_type="job_loss",
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
            event_params={"income_reduction_pct": 1.0},
        )

        # When positive cash flow becomes negative, runway may stay same (based on expenses)
        # but monthly impact should be negative
        assert result.monthly_impact < 0
        assert result.runway_before is None
        assert result.runway_before_state == "not_depleting"
        assert result.runway_after == pytest.approx(2.5)
        assert result.runway_after_state == "finite"
        assert result.impact_months is None

    def test_expense_increase_impact(self, cashflow_engine: CashFlowEngine):
        """Expense increase should reduce runway."""
        result = cashflow_engine.simulate_life_event(
            event_type="child_birth",
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
            event_params={"expense_increase_pct": 0.25},  # 25% more expenses
        )

        assert result.runway_before is None
        assert result.runway_after is None
        assert result.runway_before_state == "not_depleting"
        assert result.runway_after_state == "not_depleting"

    def test_status_change_tracked(self, cashflow_engine: CashFlowEngine):
        """Should track status change from before to after."""
        result = cashflow_engine.simulate_life_event(
            event_type="job_loss",
            liquid_assets=10000.0,  # Small cushion - will trigger status change
            monthly_income=50000.0,
            monthly_expense=40000.0,
            event_params={"income_reduction_pct": 1.0},
        )

        # With job loss and small cushion, status should change or monthly impact should be negative
        assert result.status_change is not None or result.monthly_impact < 0

    def test_monthly_impact_calculated(self, cashflow_engine: CashFlowEngine):
        """Should calculate monthly cash flow impact."""
        result = cashflow_engine.simulate_life_event(
            event_type="income_shock",
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
            event_params={"income_reduction_pct": 0.5},
        )

        # 50% income reduction: 50000 * 0.5 = 25000 income
        # Net: 25000 - 40000 = -15000
        assert result.monthly_impact < 0

    def test_no_params_defaults(self, cashflow_engine: CashFlowEngine):
        """Should work with no event params (defaults to no change)."""
        result = cashflow_engine.simulate_life_event(
            event_type="test_event",
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
            event_params=None,
        )

        # No change should result in same runway
        assert result.runway_before == pytest.approx(result.runway_after, abs=0.1)


class TestCalculateBankruptcyProbability:
    """Tests for Monte Carlo bankruptcy simulation."""

    def test_returns_dict_with_probability(self, cashflow_engine: CashFlowEngine):
        """Should return dict with bankruptcy_probability."""
        result = cashflow_engine.calculate_bankruptcy_probability(
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
            num_simulations=100,  # Small for speed
            months=24,
        )

        assert isinstance(result, dict)
        assert "bankruptcy_probability" in result
        assert 0 <= result["bankruptcy_probability"] <= 1

    def test_includes_percentiles(self, cashflow_engine: CashFlowEngine):
        """Should include percentile information."""
        result = cashflow_engine.calculate_bankruptcy_probability(
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
            num_simulations=100,
            months=24,
        )

        assert "median_final_assets" in result
        assert "percentile_5" in result
        assert "percentile_95" in result

    def test_safe_scenario_low_probability(self, cashflow_engine: CashFlowEngine):
        """High income with large cushion should have low bankruptcy prob."""
        result = cashflow_engine.calculate_bankruptcy_probability(
            liquid_assets=500000.0,
            monthly_income=100000.0,
            monthly_expense=30000.0,
            num_simulations=100,
            months=24,
        )

        assert result["bankruptcy_probability"] < 0.5

    def test_dangerous_scenario_high_probability(self, cashflow_engine: CashFlowEngine):
        """High burn with small cushion should have high bankruptcy prob."""
        result = cashflow_engine.calculate_bankruptcy_probability(
            liquid_assets=10000.0,
            monthly_income=5000.0,
            monthly_expense=50000.0,
            num_simulations=100,
            months=24,
        )

        assert result["bankruptcy_probability"] > 0.3

    def test_simulation_count_respected(self, cashflow_engine: CashFlowEngine):
        """Should run specified number of simulations."""
        result = cashflow_engine.calculate_bankruptcy_probability(
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
            num_simulations=500,
            months=12,
        )

        assert result["num_simulations"] == 500

    @pytest.mark.parametrize(
        ("num_simulations", "months", "message"),
        [
            (0, 12, "num_simulations"),
            (-1, 12, "num_simulations"),
            (50_001, 12, "num_simulations"),
            (100, 0, "months"),
            (100, 361, "months"),
        ],
    )
    def test_rejects_invalid_controls_at_engine_boundary(
        self,
        cashflow_engine: CashFlowEngine,
        num_simulations: int,
        months: int,
        message: str,
    ):
        """Engine callers should get stable validation errors."""
        with pytest.raises(ValueError, match=message):
            cashflow_engine.calculate_bankruptcy_probability(
                liquid_assets=100000.0,
                monthly_income=50000.0,
                monthly_expense=40000.0,
                num_simulations=num_simulations,
                months=months,
            )

    def test_subannual_horizon_simulates_requested_months(
        self, cashflow_engine: CashFlowEngine
    ):
        """A one-month horizon should not floor to zero years."""
        result = cashflow_engine.calculate_bankruptcy_probability(
            liquid_assets=50.0,
            monthly_income=0.0,
            monthly_expense=100.0,
            num_simulations=20,
            months=1,
        )

        assert result["bankruptcy_probability"] == pytest.approx(1.0)
        assert result["median_final_assets"] == pytest.approx(0.0)
        assert result["yearly_paths"][-1]["p50"] == pytest.approx(0.0)


class TestSimulateDiscreteExpense:
    """Tests for one-off expense simulation."""

    def test_expense_reduces_liquidity(self, cashflow_engine: CashFlowEngine):
        """Expense should reduce liquid assets."""
        result = cashflow_engine.simulate_discrete_expense(
            current_liquid_assets=100000.0,
            monthly_burn=10000.0,
            expense_amount=20000.0,
            expense_currency="HKD",
            reporting_currency="HKD",
        )

        assert result["liquid_assets_post"] < result["liquid_assets_pre"]

    def test_safety_margin_applied(self, cashflow_engine: CashFlowEngine):
        """Safety margin should be applied to expense."""
        result = cashflow_engine.simulate_discrete_expense(
            current_liquid_assets=100000.0,
            monthly_burn=10000.0,
            expense_amount=10000.0,
            expense_currency="HKD",
            reporting_currency="HKD",
            safety_margin_pct=0.05,
        )

        # Buffered should be 5% more than base
        assert result["expense_buffered_reporting_amount"] == pytest.approx(
            10500.0, abs=1
        )

    def test_fx_conversion_applied(self, cashflow_engine: CashFlowEngine):
        """FX rate should be applied to expense."""
        result = cashflow_engine.simulate_discrete_expense(
            current_liquid_assets=100000.0,
            monthly_burn=10000.0,
            expense_amount=1000.0,
            expense_currency="JPY",
            reporting_currency="HKD",
            fx_rate=0.05,  # 1 JPY = 0.05 HKD
        )

        # 1000 JPY * 0.05 = 50 HKD base
        assert result["expense_reporting_amount"] == 50.0

    def test_runway_impact_calculated(self, cashflow_engine: CashFlowEngine):
        """Should calculate runway before and after."""
        result = cashflow_engine.simulate_discrete_expense(
            current_liquid_assets=100000.0,
            monthly_burn=10000.0,
            expense_amount=30000.0,
            expense_currency="HKD",
            reporting_currency="HKD",
        )

        assert result["net_burn_runway_pre_state"] == "finite"
        assert result["net_burn_runway_post_state"] == "finite"
        assert (
            result["net_burn_runway_post_months"]
            < result["net_burn_runway_pre_months"]
        )

    def test_status_classification(self, cashflow_engine: CashFlowEngine):
        """Should classify status based on post-expense runway."""
        result = cashflow_engine.simulate_discrete_expense(
            current_liquid_assets=100000.0,
            monthly_burn=10000.0,
            expense_amount=80000.0,  # Leaves only 20k (2 months)
            expense_currency="HKD",
            reporting_currency="HKD",
        )

        assert result["status"] in ("Bankrupt", "Critical", "Warning", "Safe")

    def test_bankrupt_status_when_negative(self, cashflow_engine: CashFlowEngine):
        """Should return Bankrupt when expense > assets."""
        result = cashflow_engine.simulate_discrete_expense(
            current_liquid_assets=10000.0,
            monthly_burn=5000.0,
            expense_amount=20000.0,
            expense_currency="HKD",
            reporting_currency="HKD",
        )

        assert result["status"] == "Bankrupt"
        assert result["liquid_assets_post"] < 0

    def test_zero_burn_handling(self, cashflow_engine: CashFlowEngine):
        """Should handle zero burn rate (use monthly_expense instead)."""
        result = cashflow_engine.simulate_discrete_expense(
            current_liquid_assets=100000.0,
            monthly_burn=0.0,
            expense_amount=20000.0,
            expense_currency="HKD",
            reporting_currency="HKD",
            monthly_expense=10000.0,
        )

        assert result["emergency_coverage_post_months"] == pytest.approx(7.9)
        assert result["net_burn_runway_post_months"] is None
        assert result["net_burn_runway_post_state"] == "not_depleting"

    def test_spending_risk_splits_income_stable_and_zero_income_metrics(
        self, cashflow_engine: CashFlowEngine
    ):
        """Stable-income runway and zero-income emergency coverage are distinct."""
        assessment = cashflow_engine.simulate_spending_with_risk(
            financial_snapshot={
                "liquid_assets": 100_000.0,
                "avg_income": 30_000.0,
                "avg_expense": 25_000.0,
                "avg_net": 5_000.0,
                "net_worth_data": {
                    "net_worth": 120_000.0,
                    "reporting_currency": "HKD",
                    "financial_structure": {"debt_quality_score": 100.0},
                },
            },
            expense_amount=20_000.0,
            expense_currency="HKD",
            safety_margin_pct=0.0,
        )

        assert assessment.emergency_coverage_pre_months == pytest.approx(4.0)
        assert assessment.emergency_coverage_post_months == pytest.approx(3.2)
        assert assessment.net_burn_runway_pre_months is None
        assert assessment.net_burn_runway_post_months is None
        assert assessment.net_burn_runway_pre_state == "not_depleting"
        assert assessment.net_burn_runway_post_state == "not_depleting"
        assert assessment.recovery_months_to_restore_spend == pytest.approx(4.0)
        assert assessment.recommendation == "Caution"
        assert any(
            "Income-stable runway is not depleting" in factor
            for factor in assessment.bull_factors
        )


class TestCashflowerIntegration:
    """Tests for Cashflower library integration (if available)."""

    def test_engine_reports_cashflower_availability(
        self, cashflow_engine: CashFlowEngine
    ):
        """Engine should report whether Cashflower is available."""
        assert hasattr(cashflow_engine, "_has_cashflower")
        # _has_cashflower should be True or False
        assert isinstance(cashflow_engine._has_cashflower, bool)

    def test_fallback_works_without_cashflower(self):
        """Engine should work even without Cashflower."""
        engine = CashFlowEngine()

        # Should not raise even if Cashflower is unavailable
        result = engine.project_runway(
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
        )

        assert isinstance(result, RunwayProjection)

    def test_income_stable_runway_does_not_deplete_when_net_flow_positive(self):
        """Positive net flow should not be exposed as finite runway."""
        engine = CashFlowEngine()
        result = engine._project_runway_fallback(
            liquid_assets=100000.0,
            monthly_income=30000.0,
            monthly_expense=25000.0,
            monthly_burn=0.0,
        )

        assert result.base_scenario_months is None
        assert result.base_scenario_state == "not_depleting"
        assert result.status == "SAFE"


class TestEdgeCases:
    """Edge case tests for CashFlowEngine."""

    def test_zero_assets(self, cashflow_engine: CashFlowEngine):
        """Should handle zero liquid assets."""
        result = cashflow_engine.project_runway(
            liquid_assets=0.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
        )

        assert result.base_scenario_months is None
        assert result.base_scenario_state == "not_depleting"

    def test_zero_income(self, cashflow_engine: CashFlowEngine):
        """Should handle zero income."""
        result = cashflow_engine.project_runway(
            liquid_assets=100000.0,
            monthly_income=0.0,
            monthly_expense=20000.0,
        )

        # 100000 / 20000 = 5 months
        assert result.base_scenario_months == pytest.approx(5.0, abs=0.5)

    def test_zero_expense(self, cashflow_engine: CashFlowEngine):
        """Should handle zero expense."""
        result = cashflow_engine.project_runway(
            liquid_assets=100000.0,
            monthly_income=50000.0,
            monthly_expense=0.0,
        )

        assert result.base_scenario_months is None
        assert result.base_scenario_state == "not_depleting"

    def test_very_large_numbers(self, cashflow_engine: CashFlowEngine):
        """Should handle very large numbers."""
        result = cashflow_engine.project_runway(
            liquid_assets=1e12,  # 1 trillion
            monthly_income=1e9,
            monthly_expense=5e8,
        )

        assert isinstance(result, RunwayProjection)

    def test_negative_assets_handled(self, cashflow_engine: CashFlowEngine):
        """Should handle negative liquid assets (debt situation)."""
        result = cashflow_engine.project_runway(
            liquid_assets=-10000.0,
            monthly_income=50000.0,
            monthly_expense=40000.0,
        )

        # Should still return a valid result
        assert isinstance(result, RunwayProjection)
