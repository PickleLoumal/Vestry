from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    query: str = Field(..., description="BQL query string")
    limit: int = Field(500, description="Max records to fetch from Firefly for hydration")
    max_pages: int = Field(20, description="Max pages to fetch from Firefly for hydration")
    use_cache: bool = Field(True, description="Use cached Beancount text when available")


class QueryResponse(BaseModel):
    headers: List[str]
    rows: List[List[Any]]
    generated_at: datetime
    source: Dict[str, Any]


class DeepScanRequest(BaseModel):
    portfolio: List[str] = Field(default_factory=list, description="Optional list of portfolio tickers")
    query: Optional[str] = Field(default="Portfolio and macro watch", description="User query for Scout to determine intent")


class ChatAnalysisRequest(BaseModel):
    query: str = Field(..., description="User scenario query")
    proposed_expense: float = Field(..., description="Amount of expense")
    expense_currency: str = Field("HKD", description="Currency code")
    portfolio_context: List[str] = Field(default_factory=lambda: ["HKD", "USD", "JPY"])


# --- Quant Metrics Models ---

class AssetClass(BaseModel):
    name: str
    value: float
    allocation: float  # 0-1

class NetWorth(BaseModel):
    total_assets: float
    total_liabilities: float
    net_worth: float
    assets_breakdown: List[AssetClass]

class MonteCarloPath(BaseModel):
    year: int
    p10: float
    p50: float
    p90: float

class MonteCarloResult(BaseModel):
    iterations: int
    confidence_interval_95: Tuple[float, float]
    median_outcome: float
    success_rate: float
    simulated_paths: List[MonteCarloPath]

class RebalancingTarget(BaseModel):
    asset_class: str
    current_allocation: float
    target_allocation: float
    drift: float
    action: str  # 'Buy', 'Sell', 'Hold'
    amount: float

class Rebalancing(BaseModel):
    targets: List[RebalancingTarget]
    total_rebalance_amount: float

class BurnRate(BaseModel):
    mean: float
    volatility: str

class SurvivalRunway(BaseModel):
    months: float
    status: str

class CashFlowItem(BaseModel):
    period: str
    income: float
    expense: float
    net: float

class ShockCase(BaseModel):
    income_drop_pct: float
    expense_increase_pct: float
    baseline_income: float
    baseline_expense: float
    baseline_net: float
    shock_income: float
    shock_expense: float
    shock_net: float
    shock_burn: float

class ExpenseSpike(BaseModel):
    period: str
    expense: float
    zscore: float

class DuplicateTransaction(BaseModel):
    date: str
    description: str
    amount: float

class Anomalies(BaseModel):
    monthly_expense_spikes: List[ExpenseSpike]
    duplicate_transactions: List[DuplicateTransaction]

class QuantMetrics(BaseModel):
    burn_rate: BurnRate
    survival_runway: SurvivalRunway
    cash_flow: List[CashFlowItem]
    shock_case: ShockCase
    top_expenses: List[Tuple[str, str]]
    income_summary: List[Tuple[str, str]]
    anomalies: Anomalies
    # New Fields
    net_worth: Optional[NetWorth] = None
    monte_carlo: Optional[MonteCarloResult] = None
    rebalancing: Optional[Rebalancing] = None

class QuantMeta(BaseModel):
    transactions_analyzed: int
    date_range: Optional[Dict[str, str]] = None

class QuantData(BaseModel):
    metrics: QuantMetrics
    meta: QuantMeta
