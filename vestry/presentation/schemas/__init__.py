"""
Pydantic Schemas.

Request/Response models for API endpoints.
All schemas use strict mode for type safety.

Streaming Types:
    LogChunk, ProgressChunk, ResultChunk, ErrorChunk, StreamChunk
    are automatically registered to OpenAPI via @agent_event decorator.
    Frontend codegen will generate corresponding TypeScript types.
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

# Streaming (Agent Events - auto-registered to OpenAPI)
from vestry.presentation.schemas.streaming import (
    ErrorChunk,
    LogChunk,
    ProgressChunk,
    ResultChunk,
    StreamChunk,
)

# Registry (for app.py injection)
from vestry.presentation.schemas.registry import (
    agent_event,
    inject_schemas_to_openapi,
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
    # Streaming (Agent Events)
    "ErrorChunk",
    "LogChunk",
    "ProgressChunk",
    "ResultChunk",
    "StreamChunk",
    # Registry
    "agent_event",
    "inject_schemas_to_openapi",
]
