"""
Quant Agent Data Models.
Strong typing for LLM-friendly context.

Architecture Note:
- These models are the "source of truth" for Quant data structures
- FastAPI uses these via response_model for automatic serialization
- Custom serializers handle numpy types for JSON compatibility
"""
from __future__ import annotations
from typing import List, Tuple, Dict, Any, Optional
from pydantic import BaseModel, Field, ConfigDict, field_serializer
import numpy as np


class BurnRate(BaseModel):
    """Monthly burn rate statistics."""
    mean: float = Field(..., description="Average monthly burn rate")
    median: float = Field(..., description="Median monthly burn rate")
    std: float = Field(..., description="Standard deviation")


class SurvivalRunway(BaseModel):
    """Financial runway calculation."""
    months: float = Field(..., description="Months until cash depletion")
    status: str = Field(..., description="Status: Safe, Warning, Critical")


class CashFlowItem(BaseModel):
    """Single month cash flow entry."""
    period: str = Field(..., description="Period identifier (YYYY-MM)")
    income: float = Field(..., description="Total income for the period")
    expense: float = Field(..., description="Total expenses for the period")
    net: float = Field(..., description="Net cash flow (income - expense)")


class ShockCase(BaseModel):
    """Stress test simulation results."""
    baseline_income: float
    baseline_expense: float
    baseline_net: float
    shock_income: float
    shock_expense: float
    shock_net: float
    shock_burn: float
    income_drop_pct: float
    expense_increase_pct: float


class SimulationResult(BaseModel):
    """Discrete expense simulation output."""
    expense_original: float
    expense_currency: str
    fx_rate_used: float
    expense_base_hkd: float
    expense_buffered_hkd: float
    safety_margin_pct: float
    liquid_assets_pre: float
    liquid_assets_post: float
    runway_pre_months: float | str  # Can be "Inf"
    runway_post_months: float | str
    status: str  # Safe, Warning, Critical, Bankrupt


class AssetBreakdownItem(BaseModel):
    name: str
    value: float
    allocation: float


class NetWorth(BaseModel):
    total_assets: float
    total_liabilities: float
    net_worth: float
    assets_breakdown: List[AssetBreakdownItem]


class RebalancingTarget(BaseModel):
    asset_class: str
    current_allocation: float
    target_allocation: float
    drift: float
    action: str
    amount: float


class RebalancingResult(BaseModel):
    targets: List[RebalancingTarget]
    total_rebalance_amount: float


class MonteCarloResult(BaseModel):
    """Monte Carlo simulation results with numpy-safe serialization."""
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    iterations: int
    confidence_interval_95: tuple
    median_outcome: float
    success_rate: float
    simulated_paths: list
    
    @field_serializer('confidence_interval_95')
    def serialize_confidence_interval(self, v: tuple) -> tuple:
        """Convert numpy floats to Python floats for JSON serialization."""
        return tuple(float(x) if hasattr(x, 'item') else x for x in v)
    
    @field_serializer('simulated_paths')
    def serialize_paths(self, v: list) -> list:
        """Convert numpy floats in paths to Python floats."""
        result = []
        for item in v:
            if isinstance(item, dict):
                result.append({
                    k: float(val) if hasattr(val, 'item') else val 
                    for k, val in item.items()
                })
            else:
                result.append(item)
        return result


class Anomaly(BaseModel):
    # Expense spikes
    period: Optional[str] = None
    expense: Optional[float] = None
    zscore: Optional[float] = None
    # Duplicates
    date: Optional[str] = None
    description: Optional[str] = None
    amount: Optional[float] = None


class AnomalyReport(BaseModel):
    monthly_expense_spikes: List[Anomaly]
    duplicate_transactions: List[Anomaly]


class QuantMetrics(BaseModel):
    """Aggregated Quant metrics for deep scan."""
    burn_rate: BurnRate
    survival_runway: SurvivalRunway
    cash_flow: List[CashFlowItem]
    shock_case: ShockCase
    top_expenses: List[Tuple[str, str]]
    income_summary: List[Tuple[str, str]]
    
    # New typed fields
    net_worth: Optional[NetWorth] = None
    rebalancing: Optional[RebalancingResult] = None
    monte_carlo: Optional[MonteCarloResult] = None
    anomalies: Optional[AnomalyReport] = None

    # Legacy/Optional fields
    liquid_assets_breakdown: Optional[Dict[str, Any]] = None
    avg_monthly_income: Optional[float] = None
    avg_monthly_expense: Optional[float] = None
    avg_monthly_net_flow: Optional[float] = None


class QuantReport(BaseModel):
    """
    Complete Quant Analysis Report.
    
    This is the canonical response model for /quant/deepscan endpoint.
    FastAPI uses this via response_model for automatic JSON serialization.
    """
    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        ser_json_inf_nan='constants',  # Serialize Inf/NaN as JSON constants
    )
    
    focus: str = "Financial Health"
    metrics: QuantMetrics
    meta: Dict[str, Any] = Field(default_factory=dict, description="Metadata (timestamp, tx_count, etc.)")
    issues: List[str] = Field(default_factory=list, description="Data integrity warnings")


class SpendingSimulationReport(BaseModel):
    """
    Report for discrete spending simulation.
    Used by ChatAnalysisService.
    """
    simulation: SimulationResult
    metrics: Dict[str, Any]  # Can be refined further if needed
