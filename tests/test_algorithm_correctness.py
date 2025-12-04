"""
Algorithm Correctness Tests.

Tests core financial calculation logic.
CRITICAL: Wrong calculations = wrong financial decisions.
"""
import pytest
import numpy as np

from vestry.agents.quant.simulations import simulate_runway, simulate_shock, simulate_discrete_expense
from vestry.agents.quant.analytics import calculate_burn_stats


class TestRunwayCalculation:
    """
    Test runway calculation logic.
    
    CRITICAL: Users rely on this to know how long their money will last.
    """
    
    def test_runway_positive_cashflow_returns_infinite(self):
        """
        Test that positive cash flow (income > expense) returns infinite runway.
        
        Logic: If you're saving money, you won't run out.
        """
        result = simulate_runway(
            current_cash=100000,
            monthly_burn=0,  # Not burning
            monthly_expense=5000,
            monthly_income=8000  # Saving 3000/month
        )
        
        # ASSERT: Runway should be infinite (9999.0 is our "infinity")
        assert result["months"] == 9999.0
        assert result["status"] == "Safe"
        assert result["net_flow"] == 3000.0
    
    def test_runway_negative_cashflow_calculates_correctly(self):
        """
        Test runway calculation when burning cash.
        
        Logic: Cash / Monthly Burn = Months until broke
        """
        result = simulate_runway(
            current_cash=120000,
            monthly_burn=10000,
            monthly_expense=15000,
            monthly_income=5000  # Burning 10000/month
        )
        
        # ASSERT: 120000 / 10000 = 12 months
        assert result["months"] == 12.0
        assert result["status"] in ["Safe", "Warning"]  # 12 months is safe
        assert result["net_flow"] == -10000.0
    
    def test_runway_critical_status_under_3_months(self):
        """
        Test that runway < 3 months triggers Critical status.
        """
        result = simulate_runway(
            current_cash=20000,
            monthly_burn=10000,
            monthly_expense=10000,
            monthly_income=0
        )
        
        # ASSERT: 2 months should be Critical
        assert result["months"] == 2.0
        assert result["status"] == "Critical"
    
    def test_runway_warning_status_3_to_6_months(self):
        """
        Test that runway 3-6 months triggers Warning status.
        """
        result = simulate_runway(
            current_cash=50000,
            monthly_burn=10000,
            monthly_expense=10000,
            monthly_income=0
        )
        
        # ASSERT: 5 months should be Warning
        assert result["months"] == 5.0
        assert result["status"] == "Warning"
    
    def test_runway_zero_cash_returns_debt_status(self):
        """
        Test that zero or negative cash returns Debt status.
        """
        result = simulate_runway(
            current_cash=0,
            monthly_burn=5000,
            monthly_expense=5000,
            monthly_income=0
        )
        
        # ASSERT: No cash = Debt
        assert result["months"] == 0.0
        assert result["status"] == "Debt"


class TestShockScenario:
    """
    Test shock scenario calculations.
    
    CRITICAL: Users need accurate stress test results.
    """
    
    def test_shock_reduces_income_correctly(self):
        """
        Test that income drop percentage is applied correctly.
        """
        result = simulate_shock(
            monthly_income=10000,
            monthly_expense=6000,
            income_drop_pct=0.2,  # 20% drop
            expense_increase_pct=0.0
        )
        
        # ASSERT: 10000 * 0.8 = 8000
        assert result["baseline_income"] == 10000
        assert result["shock_income"] == 8000
        assert result["income_drop_pct"] == 0.2
    
    def test_shock_increases_expense_correctly(self):
        """
        Test that expense increase percentage is applied correctly.
        """
        result = simulate_shock(
            monthly_income=10000,
            monthly_expense=6000,
            income_drop_pct=0.0,
            expense_increase_pct=0.15  # 15% increase
        )
        
        # ASSERT: 6000 * 1.15 = 6900
        assert result["baseline_expense"] == 6000
        assert result["shock_expense"] == 6900
        assert result["expense_increase_pct"] == 0.15
    
    def test_shock_calculates_net_flow_correctly(self):
        """
        Test that shock net flow is calculated correctly.
        
        Logic: Shock Net = Shock Income - Shock Expense
        """
        result = simulate_shock(
            monthly_income=10000,
            monthly_expense=6000,
            income_drop_pct=0.2,  # Income: 8000
            expense_increase_pct=0.15  # Expense: 6900
        )
        
        # ASSERT: 8000 - 6900 = 1100
        assert result["baseline_net"] == 4000  # 10000 - 6000
        assert result["shock_net"] == 1100  # 8000 - 6900
    
    def test_shock_burn_is_zero_when_positive_cashflow(self):
        """
        Test that shock_burn is 0 when still cash flow positive.
        """
        result = simulate_shock(
            monthly_income=10000,
            monthly_expense=5000,
            income_drop_pct=0.1,  # Income: 9000
            expense_increase_pct=0.1  # Expense: 5500
        )
        
        # ASSERT: Still positive (9000 - 5500 = 3500), so burn = 0
        assert result["shock_net"] == 3500
        assert result["shock_burn"] == 0.0
    
    def test_shock_burn_is_positive_when_negative_cashflow(self):
        """
        Test that shock_burn is positive when cash flow becomes negative.
        """
        result = simulate_shock(
            monthly_income=10000,
            monthly_expense=8000,
            income_drop_pct=0.3,  # Income: 7000
            expense_increase_pct=0.2  # Expense: 9600
        )
        
        # ASSERT: Negative (7000 - 9600 = -2600), so burn = 2600
        assert result["shock_net"] == -2600
        assert result["shock_burn"] == 2600


class TestDiscreteExpenseSimulation:
    """
    Test discrete expense simulation (e.g., "Can I afford this trip?").
    
    CRITICAL: Users make purchase decisions based on this.
    """
    
    def test_discrete_expense_affordable_scenario(self):
        """
        Test scenario where expense is affordable.
        """
        result = simulate_discrete_expense(
            current_liquid_assets=200000,
            monthly_burn=10000,
            expense_amount=50000,
            expense_currency="HKD",
            fx_rate=1.0,
            safety_margin_pct=0.05
        )
        
        # ASSERT: Should be affordable
        assert result["status"] in ["Safe", "Warning"]
        assert result["liquid_assets_post"] > 0
        # 200000 - 50000 - (50000 * 0.05) = 147500
        assert result["liquid_assets_post"] == 147500
    
    def test_discrete_expense_critical_scenario(self):
        """
        Test scenario where expense leaves little buffer.
        """
        result = simulate_discrete_expense(
            current_liquid_assets=60000,
            monthly_burn=10000,
            expense_amount=50000,
            expense_currency="HKD",
            fx_rate=1.0,
            safety_margin_pct=0.05
        )
        
        # ASSERT: Should be Critical or Warning
        # 60000 - 52500 = 7500 left, only 0.75 months runway
        assert result["status"] in ["Critical", "Warning"]
        assert result["liquid_assets_post"] == 7500
    
    def test_discrete_expense_bankrupt_scenario(self):
        """
        Test scenario where expense exceeds available cash.
        """
        result = simulate_discrete_expense(
            current_liquid_assets=30000,
            monthly_burn=5000,
            expense_amount=50000,
            expense_currency="HKD",
            fx_rate=1.0,
            safety_margin_pct=0.05
        )
        
        # ASSERT: Should be Bankrupt
        assert result["status"] == "Bankrupt"
        assert result["liquid_assets_post"] < 0
    
    def test_discrete_expense_fx_conversion(self):
        """
        Test that foreign currency is converted correctly.
        """
        result = simulate_discrete_expense(
            current_liquid_assets=100000,
            monthly_burn=5000,
            expense_amount=1000,  # 1000 USD
            expense_currency="USD",
            fx_rate=7.8,  # 1 USD = 7.8 HKD
            safety_margin_pct=0.05
        )
        
        # ASSERT: 1000 USD * 7.8 = 7800 HKD
        assert result["expense_base_hkd"] == 7800
        # With 5% buffer: 7800 * 1.05 = 8190
        assert result["expense_buffered_hkd"] == 8190
        # Remaining: 100000 - 8190 = 91810
        assert result["liquid_assets_post"] == 91810


class TestBurnRateStatistics:
    """
    Test burn rate statistical calculations.
    
    CRITICAL: Users track spending volatility with this.
    """
    
    def test_burn_stats_calculates_mean_correctly(self):
        """
        Test that mean burn rate is calculated correctly.
        """
        burn_series = [1000, 2000, 3000, 4000, 5000]
        
        result = calculate_burn_stats(burn_series)
        
        # ASSERT: Mean = 3000
        assert result["mean"] == 3000
    
    def test_burn_stats_calculates_median_correctly(self):
        """
        Test that median burn rate is calculated correctly.
        """
        burn_series = [1000, 2000, 3000, 4000, 10000]  # Outlier
        
        result = calculate_burn_stats(burn_series)
        
        # ASSERT: Median = 3000 (not affected by outlier)
        assert result["median"] == 3000
    
    def test_burn_stats_detects_high_volatility(self):
        """
        Test that high volatility is detected.
        """
        burn_series = [1000, 5000, 2000, 8000, 1500]  # Very volatile
        
        result = calculate_burn_stats(burn_series)
        
        # ASSERT: Should be marked as High volatility
        # (std / mean > 0.2)
        assert result["volatility"] == "High"
    
    def test_burn_stats_detects_low_volatility(self):
        """
        Test that low volatility is detected.
        """
        burn_series = [5000, 5100, 4900, 5050, 4950]  # Very stable
        
        result = calculate_burn_stats(burn_series)
        
        # ASSERT: Should be marked as Low volatility
        assert result["volatility"] == "Low"
    
    def test_burn_stats_handles_empty_series(self):
        """
        Test that empty series returns safe defaults.
        """
        result = calculate_burn_stats([])
        
        # ASSERT: Should return zeros
        assert result["mean"] == 0.0
        assert result["median"] == 0.0
        assert result["std"] == 0.0
        assert result["volatility"] == "Unknown"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

