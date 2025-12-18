"""
Pydantic Schemas.

Request/Response models for API endpoints.
All schemas use strict mode for type safety.
"""

from vestry.presentation.schemas.agents import (
    ChatAnalysisRequest,
    ChatStreamRequest,
    ChatStreamRequestV3,
    ChatStreamResponseV3,
    DeepScanRequest,
    ExecutionMetadata,
    IntentInfo,
)
from vestry.presentation.schemas.beancount import QueryRequest, QueryResponse
from vestry.presentation.schemas.contracts import (
    ChatContractResponse,
    ComplianceAudit,
    DeepContextFramework,
    EligibilityItem,
    ExecutionStep,
    GeneralAdviceResponse,
    IntentType,
    MonetaryAmount,
    QuantitativeImpact,
    ResponseType,
    Scenario,
    StrategicSimulationMatrix,
    SummaryCard,
    TacticalActionProtocol,
)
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
    "ChatStreamRequest",
    "ChatStreamRequestV3",
    "ChatStreamResponseV3",
    "DeepScanRequest",
    "ExecutionMetadata",
    "IntentInfo",
    # Beancount
    "QueryRequest",
    "QueryResponse",
    # Contracts (NEW)
    "ChatContractResponse",
    "ComplianceAudit",
    "DeepContextFramework",
    "EligibilityItem",
    "ExecutionStep",
    "GeneralAdviceResponse",
    "IntentType",
    "MonetaryAmount",
    "QuantitativeImpact",
    "ResponseType",
    "Scenario",
    "StrategicSimulationMatrix",
    "SummaryCard",
    "TacticalActionProtocol",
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
