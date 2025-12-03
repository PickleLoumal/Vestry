"""
Pydantic Schemas.

Request/Response models for API endpoints.
All schemas use strict mode for type safety.
"""

from vestry.presentation.schemas.agents import ChatAnalysisRequest, DeepScanRequest
from vestry.presentation.schemas.beancount import QueryRequest, QueryResponse
from vestry.presentation.schemas.quant import (
    Anomalies,
    AssetClass,
    BurnRate,
    CashFlowItem,
    DuplicateTransaction,
    ExpenseSpike,
    MonteCarloPath,
    MonteCarloResult,
    NetWorth,
    QuantData,
    QuantMeta,
    QuantMetrics,
    Rebalancing,
    RebalancingTarget,
    ShockCase,
    SurvivalRunway,
)

__all__ = [
    # Agents
    "ChatAnalysisRequest",
    "DeepScanRequest",
    # Beancount
    "QueryRequest",
    "QueryResponse",
    # Quant
    "Anomalies",
    "AssetClass",
    "BurnRate",
    "CashFlowItem",
    "DuplicateTransaction",
    "ExpenseSpike",
    "MonteCarloPath",
    "MonteCarloResult",
    "NetWorth",
    "QuantData",
    "QuantMeta",
    "QuantMetrics",
    "Rebalancing",
    "RebalancingTarget",
    "ShockCase",
    "SurvivalRunway",
]

