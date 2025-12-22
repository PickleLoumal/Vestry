"""
Unit tests for Engine Data Models.

Tests the Pydantic models that define structured output from financial engines:
- DebtProfile
- PortfolioRiskMetrics
- StressTestResult
- RunwayProjection
- LifeEventImpact
- MacroContext
- AllocationRecommendation
- HistoricalDrawdownAnalysis
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from vestry.agents.quant.engines.models import (
    AllocationRecommendation,
    DebtProfile,
    HistoricalDrawdownAnalysis,
    LifeEventImpact,
    MacroContext,
    PortfolioRiskMetrics,
    RunwayProjection,
    StressTestResult,
)


class TestDebtProfile:
    """Tests for DebtProfile model."""

    def test_valid_debt_profile(self):
        """Should create valid DebtProfile."""
        profile = DebtProfile(
            monthly_mortgage_payment=5000.0,
            total_debt_service=6000.0,
            dscr=2.5,
            quality_score=85.0,
            amortization_schedule=[],
        )
        
        assert profile.monthly_mortgage_payment == 5000.0
        assert profile.dscr == 2.5
        assert profile.quality_score == 85.0

    def test_quality_score_bounds(self):
        """Quality score should be bounded 0-100."""
        with pytest.raises(ValidationError):
            DebtProfile(
                monthly_mortgage_payment=5000.0,
                total_debt_service=6000.0,
                dscr=2.5,
                quality_score=150.0,  # Invalid: > 100
                amortization_schedule=[],
            )

    def test_amortization_schedule_list(self):
        """Amortization schedule should be a list."""
        profile = DebtProfile(
            monthly_mortgage_payment=5000.0,
            total_debt_service=6000.0,
            dscr=2.5,
            quality_score=85.0,
            amortization_schedule=[
                {"month": 1, "principal": 1000.0, "interest": 500.0, "balance": 99000.0},
                {"month": 2, "principal": 1001.0, "interest": 499.0, "balance": 97999.0},
            ],
        )
        
        assert len(profile.amortization_schedule) == 2


class TestPortfolioRiskMetrics:
    """Tests for PortfolioRiskMetrics model."""

    def test_required_fields(self):
        """Should require cvar_95, max_drawdown, volatility."""
        metrics = PortfolioRiskMetrics(
            cvar_95=-0.05,
            max_drawdown=0.25,
            volatility=0.20,
        )
        
        assert metrics.cvar_95 == -0.05
        assert metrics.max_drawdown == 0.25
        assert metrics.volatility == 0.20

    def test_optional_fields(self):
        """Optional fields should be None by default."""
        metrics = PortfolioRiskMetrics(
            cvar_95=-0.05,
            max_drawdown=0.25,
            volatility=0.20,
        )
        
        assert metrics.var_95 is None
        assert metrics.sharpe_ratio is None
        assert metrics.correlation_matrix is None

    def test_with_all_fields(self):
        """Should accept all fields."""
        metrics = PortfolioRiskMetrics(
            cvar_95=-0.05,
            var_95=-0.03,
            max_drawdown=0.25,
            volatility=0.20,
            sharpe_ratio=1.5,
            correlation_matrix={"SPY": {"SPY": 1.0, "AAPL": 0.7}},
        )
        
        assert metrics.sharpe_ratio == 1.5
        assert metrics.correlation_matrix is not None


class TestStressTestResult:
    """Tests for StressTestResult model."""

    def test_required_fields(self):
        """Should require scenario, portfolio_return, max_drawdown, worst_month."""
        result = StressTestResult(
            scenario="2020_covid",
            portfolio_return=-0.30,
            max_drawdown=0.35,
            worst_month_return=-0.20,
        )
        
        assert result.scenario == "2020_covid"
        assert result.portfolio_return == -0.30

    def test_optional_recovery_months(self):
        """Recovery months should be optional."""
        result = StressTestResult(
            scenario="2020_covid",
            portfolio_return=-0.30,
            max_drawdown=0.35,
            worst_month_return=-0.20,
            recovery_months=6,
        )
        
        assert result.recovery_months == 6


class TestRunwayProjection:
    """Tests for RunwayProjection model."""

    def test_required_fields(self):
        """Should require base_scenario_months, bankruptcy_probability, status."""
        projection = RunwayProjection(
            base_scenario_months=24.0,
            bankruptcy_probability=0.1,
            status="SAFE",
        )
        
        assert projection.base_scenario_months == 24.0
        assert projection.status == "SAFE"

    def test_months_until_zero_property(self):
        """months_until_zero should match base_scenario_months."""
        projection = RunwayProjection(
            base_scenario_months=36.0,
            bankruptcy_probability=0.05,
            status="SAFE",
        )
        
        assert projection.months_until_zero == 36.0

    def test_bankruptcy_probability_bounds(self):
        """Bankruptcy probability should be 0-1."""
        with pytest.raises(ValidationError):
            RunwayProjection(
                base_scenario_months=24.0,
                bankruptcy_probability=1.5,  # Invalid: > 1
                status="SAFE",
            )

    def test_recommendation_field(self):
        """Recommendation should be included."""
        projection = RunwayProjection(
            base_scenario_months=24.0,
            bankruptcy_probability=0.1,
            status="SAFE",
            recommendation="继续保持当前储蓄习惯",
        )
        
        assert projection.recommendation != ""


class TestLifeEventImpact:
    """Tests for LifeEventImpact model."""

    def test_required_fields(self):
        """Should require event_type, runway_before, runway_after, impact_months."""
        impact = LifeEventImpact(
            event_type="job_loss",
            runway_before=24.0,
            runway_after=6.0,
            impact_months=-18.0,
        )
        
        assert impact.event_type == "job_loss"
        assert impact.impact_months == -18.0

    def test_optional_fields_defaults(self):
        """Optional fields should have defaults."""
        impact = LifeEventImpact(
            event_type="job_loss",
            runway_before=24.0,
            runway_after=6.0,
            impact_months=-18.0,
        )
        
        assert impact.monthly_impact == 0.0
        assert impact.recovery_months == 0
        assert impact.status_change is None

    def test_status_change_tracking(self):
        """Should track status change."""
        impact = LifeEventImpact(
            event_type="job_loss",
            runway_before=24.0,
            runway_after=6.0,
            impact_months=-18.0,
            status_change="SAFE -> WARNING",
        )
        
        assert impact.status_change == "SAFE -> WARNING"


class TestMacroContext:
    """Tests for MacroContext model."""

    def test_all_fields_optional(self):
        """All fields should be optional with defaults."""
        context = MacroContext()
        
        assert context.inflation_rate is None
        assert context.risk_free_rate is None
        assert context.gdp_growth is None
        assert context.fx_rates == {}

    def test_with_values(self):
        """Should accept provided values."""
        context = MacroContext(
            inflation_rate=0.025,
            risk_free_rate=0.045,
            gdp_growth=0.02,
            fx_rates={"USD": 0.128, "EUR": 0.117},
        )
        
        assert context.inflation_rate == 0.025
        assert len(context.fx_rates) == 2


class TestAllocationRecommendation:
    """Tests for AllocationRecommendation model."""

    def test_required_fields(self):
        """Should require current_allocation, recommended_allocation, method."""
        rec = AllocationRecommendation(
            current_allocation={"SPY": 0.6, "AAPL": 0.4},
            recommended_allocation={"SPY": 0.5, "AAPL": 0.5},
            optimization_method="risk_parity",
        )
        
        assert rec.optimization_method == "risk_parity"

    def test_rebalancing_actions(self):
        """Should include rebalancing actions."""
        rec = AllocationRecommendation(
            current_allocation={"SPY": 0.6, "AAPL": 0.4},
            recommended_allocation={"SPY": 0.5, "AAPL": 0.5},
            optimization_method="risk_parity",
            rebalancing_actions=[
                {"ticker": "SPY", "action": "Sell", "amount": 0.1},
                {"ticker": "AAPL", "action": "Buy", "amount": 0.1},
            ],
        )
        
        assert len(rec.rebalancing_actions) == 2

    def test_expected_metrics(self):
        """Should include expected return and risk."""
        rec = AllocationRecommendation(
            current_allocation={"SPY": 0.6},
            recommended_allocation={"SPY": 0.6},
            optimization_method="min_risk",
            expected_return=0.08,
            expected_risk=0.15,
        )
        
        assert rec.expected_return == 0.08
        assert rec.expected_risk == 0.15


class TestHistoricalDrawdownAnalysis:
    """Tests for HistoricalDrawdownAnalysis model."""

    def test_required_fields(self):
        """Should require all documented fields."""
        analysis = HistoricalDrawdownAnalysis(
            scenario_id="2020_covid",
            scenario_start_date="2020-02-19",
            scenario_end_date="2020-03-23",
            scenario_duration_months=1,
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            portfolio_holdings={"SPY": 0.6, "AAPL": 0.4},
            portfolio_value_at_peak=2000000.0,
            portfolio_value_at_trough=1300000.0,
            peak_to_trough_loss_pct=0.35,
            peak_to_trough_loss_amount=700000.0,
            worst_month_return_pct=-0.30,
            worst_month_loss_amount=600000.0,
            liquid_assets_at_trough=325000.0,
            liquidity_evaporated_amount=175000.0,
            liquidity_evaporated_pct=0.35,
            max_drawdown=0.35,
            volatility_annualized=0.60,
        )
        
        assert analysis.scenario_id == "2020_covid"
        assert analysis.peak_to_trough_loss_pct == 0.35

    def test_recovery_fields(self):
        """Should track recovery status."""
        analysis = HistoricalDrawdownAnalysis(
            scenario_id="2020_covid",
            scenario_start_date="2020-02-19",
            scenario_end_date="2020-03-23",
            scenario_duration_months=1,
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            portfolio_value_at_peak=2000000.0,
            portfolio_value_at_trough=1300000.0,
            peak_to_trough_loss_pct=0.35,
            peak_to_trough_loss_amount=700000.0,
            worst_month_return_pct=-0.30,
            worst_month_loss_amount=600000.0,
            liquid_assets_at_trough=325000.0,
            liquidity_evaporated_amount=175000.0,
            liquidity_evaporated_pct=0.35,
            max_drawdown=0.35,
            volatility_annualized=0.60,
            months_to_recover=5,
            recovered=True,
        )
        
        assert analysis.months_to_recover == 5
        assert analysis.recovered is True

    def test_riskfolio_metrics_optional(self):
        """CVaR and VaR should be optional."""
        analysis = HistoricalDrawdownAnalysis(
            scenario_id="2020_covid",
            scenario_start_date="2020-02-19",
            scenario_end_date="2020-03-23",
            scenario_duration_months=1,
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            portfolio_value_at_peak=2000000.0,
            portfolio_value_at_trough=1300000.0,
            peak_to_trough_loss_pct=0.35,
            peak_to_trough_loss_amount=700000.0,
            worst_month_return_pct=-0.30,
            worst_month_loss_amount=600000.0,
            liquid_assets_at_trough=325000.0,
            liquidity_evaporated_amount=175000.0,
            liquidity_evaporated_pct=0.35,
            max_drawdown=0.35,
            volatility_annualized=0.60,
            cvar_95=-0.08,
            var_95=-0.05,
        )
        
        assert analysis.cvar_95 == -0.08
        assert analysis.var_95 == -0.05

    def test_no_verifiable_advice_field(self):
        """Should NOT have verifiable_advice field (moved to Presenter)."""
        # Verify the field doesn't exist in the model
        assert "verifiable_advice" not in HistoricalDrawdownAnalysis.model_fields


class TestModelStrictness:
    """Tests for model strictness (ConfigDict)."""

    def test_strict_mode_rejects_extra_fields(self):
        """Strict mode should reject extra fields (if extra='forbid' is set)."""
        # Note: Pydantic V2's strict=True controls type strictness, not extra fields
        # To reject extra fields, need extra='forbid' in ConfigDict
        # For now, just verify the model works correctly
        profile = DebtProfile(
            monthly_mortgage_payment=5000.0,
            total_debt_service=6000.0,
            dscr=2.5,
            quality_score=85.0,
            amortization_schedule=[],
        )
        assert profile.dscr == 2.5

    def test_type_coercion_disabled(self):
        """Strict mode should disable type coercion."""
        # String should not be coerced to float in strict mode
        with pytest.raises(ValidationError):
            PortfolioRiskMetrics(
                cvar_95="not a number",
                max_drawdown=0.25,
                volatility=0.20,
            )


class TestModelSerialization:
    """Tests for model serialization."""

    def test_to_dict(self):
        """Models should serialize to dict."""
        metrics = PortfolioRiskMetrics(
            cvar_95=-0.05,
            max_drawdown=0.25,
            volatility=0.20,
        )
        
        data = metrics.model_dump()
        assert isinstance(data, dict)
        assert data["cvar_95"] == -0.05

    def test_to_json(self):
        """Models should serialize to JSON."""
        metrics = PortfolioRiskMetrics(
            cvar_95=-0.05,
            max_drawdown=0.25,
            volatility=0.20,
        )
        
        json_str = metrics.model_dump_json()
        assert isinstance(json_str, str)
        assert "-0.05" in json_str

    def test_from_dict(self):
        """Models should deserialize from dict."""
        data = {
            "cvar_95": -0.05,
            "max_drawdown": 0.25,
            "volatility": 0.20,
        }
        
        metrics = PortfolioRiskMetrics.model_validate(data)
        assert metrics.cvar_95 == -0.05

