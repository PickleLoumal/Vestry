"""
Quant metrics schemas.

Pydantic models for quantitative analysis results.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class AssetClass(BaseModel):
    """Asset class allocation."""

    model_config = ConfigDict(strict=True)

    name: str = Field(..., description="Asset class name (e.g., 'Equities', 'Bonds')")
    value: float = Field(..., description="Total value in base currency")
    allocation: float = Field(
        ...,
        ge=0,
        le=1,
        description="Allocation percentage as decimal (0-1)",
    )


class NetWorth(BaseModel):
    """Net worth breakdown."""

    model_config = ConfigDict(strict=True)

    total_assets: float = Field(..., description="Total asset value")
    total_liabilities: float = Field(..., description="Total liability value")
    net_worth: float = Field(..., description="Net worth (assets - liabilities)")
    assets_breakdown: list[AssetClass] = Field(
        default_factory=list,
        description="Breakdown by asset class",
    )


class MonteCarloPath(BaseModel):
    """Single year projection from Monte Carlo simulation."""

    model_config = ConfigDict(strict=True)

    year: int = Field(..., description="Projection year")
    p10: float = Field(..., description="10th percentile outcome")
    p50: float = Field(..., description="50th percentile (median) outcome")
    p90: float = Field(..., description="90th percentile outcome")


class MonteCarloResult(BaseModel):
    """Monte Carlo simulation results."""

    model_config = ConfigDict(strict=True)

    iterations: int = Field(..., description="Number of simulation iterations")
    confidence_interval_95: tuple[float, float] = Field(
        ...,
        description="95% confidence interval (lower, upper)",
    )
    median_outcome: float = Field(..., description="Median projected outcome")
    success_rate: float = Field(
        ...,
        ge=0,
        le=1,
        description="Probability of achieving financial goals (0-1)",
    )
    simulated_paths: list[MonteCarloPath] = Field(
        default_factory=list,
        description="Year-by-year projection paths",
    )


class RebalancingTarget(BaseModel):
    """Single asset class rebalancing recommendation."""

    model_config = ConfigDict(strict=True)

    asset_class: str = Field(..., description="Asset class name")
    current_allocation: float = Field(
        ...,
        ge=0,
        le=1,
        description="Current allocation (0-1)",
    )
    target_allocation: float = Field(
        ...,
        ge=0,
        le=1,
        description="Target allocation (0-1)",
    )
    drift: float = Field(..., description="Drift from target (current - target)")
    action: str = Field(
        ...,
        description="Recommended action: 'Buy', 'Sell', or 'Hold'",
        pattern=r"^(Buy|Sell|Hold)$",
    )
    amount: float = Field(..., description="Amount to buy/sell in base currency")


class Rebalancing(BaseModel):
    """Portfolio rebalancing recommendations."""

    model_config = ConfigDict(strict=True)

    targets: list[RebalancingTarget] = Field(
        default_factory=list,
        description="Rebalancing recommendations per asset class",
    )
    total_rebalance_amount: float = Field(
        ...,
        description="Total value to be rebalanced",
    )


class BurnRate(BaseModel):
    """Monthly burn rate metrics."""

    model_config = ConfigDict(strict=True)

    mean: float = Field(..., description="Average monthly burn rate")
    volatility: str = Field(
        ...,
        description="Volatility assessment: 'low', 'medium', or 'high'",
    )


class SurvivalRunway(BaseModel):
    """Financial runway analysis."""

    model_config = ConfigDict(strict=True)

    months: float = Field(..., description="Estimated runway in months")
    status: str = Field(
        ...,
        description="Status: 'healthy', 'caution', or 'critical'",
    )


class CashFlowItem(BaseModel):
    """Periodic cash flow data."""

    model_config = ConfigDict(strict=True)

    period: str = Field(..., description="Period identifier (e.g., '2024-01')")
    income: float = Field(..., description="Total income for period")
    expense: float = Field(..., description="Total expenses for period")
    net: float = Field(..., description="Net cash flow (income - expense)")


class ShockCase(BaseModel):
    """Stress test scenario results."""

    model_config = ConfigDict(strict=True)

    income_drop_pct: float = Field(..., description="Simulated income drop percentage")
    expense_increase_pct: float = Field(
        ...,
        description="Simulated expense increase percentage",
    )
    baseline_income: float = Field(..., description="Baseline income")
    baseline_expense: float = Field(..., description="Baseline expense")
    baseline_net: float = Field(..., description="Baseline net cash flow")
    shock_income: float = Field(..., description="Post-shock income")
    shock_expense: float = Field(..., description="Post-shock expense")
    shock_net: float = Field(..., description="Post-shock net cash flow")
    shock_burn: float = Field(..., description="Post-shock burn rate")


class ExpenseSpike(BaseModel):
    """Detected expense anomaly."""

    model_config = ConfigDict(strict=True)

    period: str = Field(..., description="Period with anomaly")
    expense: float = Field(..., description="Expense amount")
    zscore: float = Field(..., description="Z-score (standard deviations from mean)")


class DuplicateTransaction(BaseModel):
    """Potential duplicate transaction."""

    model_config = ConfigDict(strict=True)

    date: str = Field(..., description="Transaction date")
    description: str = Field(..., description="Transaction description")
    amount: float = Field(..., description="Transaction amount")


class Anomalies(BaseModel):
    """Detected anomalies in financial data."""

    model_config = ConfigDict(strict=True)

    monthly_expense_spikes: list[ExpenseSpike] = Field(
        default_factory=list,
        description="Months with unusually high expenses",
    )
    duplicate_transactions: list[DuplicateTransaction] = Field(
        default_factory=list,
        description="Potential duplicate transactions",
    )


class QuantMetrics(BaseModel):
    """Complete quantitative analysis metrics."""

    model_config = ConfigDict(strict=True)

    burn_rate: BurnRate = Field(..., description="Monthly burn rate analysis")
    survival_runway: SurvivalRunway = Field(..., description="Financial runway")
    cash_flow: list[CashFlowItem] = Field(
        default_factory=list,
        description="Historical cash flow data",
    )
    shock_case: ShockCase = Field(..., description="Stress test results")
    top_expenses: list[tuple[str, str]] = Field(
        default_factory=list,
        description="Top expense categories [(category, amount)]",
    )
    income_summary: list[tuple[str, str]] = Field(
        default_factory=list,
        description="Income sources [(source, amount)]",
    )
    anomalies: Anomalies = Field(..., description="Detected anomalies")
    net_worth: NetWorth | None = Field(
        default=None,
        description="Net worth breakdown (optional)",
    )
    monte_carlo: MonteCarloResult | None = Field(
        default=None,
        description="Monte Carlo simulation results (optional)",
    )
    rebalancing: Rebalancing | None = Field(
        default=None,
        description="Rebalancing recommendations (optional)",
    )


class QuantMeta(BaseModel):
    """Metadata about quantitative analysis."""

    model_config = ConfigDict(strict=True)

    transactions_analyzed: int = Field(
        ...,
        description="Number of transactions analyzed",
    )
    date_range: dict[str, str] | None = Field(
        default=None,
        description="Date range of analyzed data {'start': '...', 'end': '...'}",
    )


class QuantData(BaseModel):
    """Complete quantitative analysis response."""

    model_config = ConfigDict(strict=True)

    metrics: QuantMetrics = Field(..., description="All computed metrics")
    meta: QuantMeta = Field(..., description="Analysis metadata")


class QuantDeepScanRequest(BaseModel):
    """Request parameters for Quant deep scan."""

    model_config = ConfigDict(strict=True)

    limit: int = Field(
        default=500,
        ge=1,
        le=1000,
        description="Number of transactions per page to fetch",
    )
    max_pages: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of pages to fetch",
    )
    cash_flow_months: int = Field(
        default=12,
        ge=1,
        le=60,
        description="Number of months to analyze for cash flow",
    )
    shock_income_drop_pct: float = Field(
        default=0.2,
        ge=0,
        le=1,
        description="Income drop percentage for stress test (0-1)",
    )
    shock_expense_increase_pct: float = Field(
        default=0.15,
        ge=0,
        le=1,
        description="Expense increase percentage for stress test (0-1)",
    )
    fx_rates: dict[str, float] | None = Field(
        default=None,
        description="Custom FX rates (currency -> HKD rate)",
    )

