"""
Pydantic Schemas - API Data Transfer Objects.

Request/Response models for all API endpoints. All schemas use
`ConfigDict(strict=True)` for strict type validation.

Schema Categories:
    agents:
        Chat request/response models for SDUI endpoints.
        - `ChatStreamRequest`: Main request schema
        - `ChatStreamResponseV3`: Structured multi-format output
        - `IntentInfo`, `ExecutionMetadata`: Metadata schemas

    quant:
        Financial data models for Quant agent responses.
        - `QuantMetrics`, `BurnRate`, `NetWorth`, `CashFlowItem`
        - `MonteCarloResult`, `SurvivalRunway`, `ShockCase`

    beancount:
        Ledger query request/response.
        - `QueryRequest`, `QueryResponse`

    contracts:
        SDUI response contracts for frontend rendering.
        - `ChatContractResponse`, `TacticalActionProtocol`
        - `SummaryCard`, `DeepContextFramework`

    streaming:
        Agent event chunks for NDJSON streaming.
        - `LogChunk`: Agent activity updates (Anti-Dopamine UX)
        - `ProgressChunk`: Multi-step operation progress
        - `ResultChunk`: Final payload with dual-path support:
          * `data`: SDUI widgets for LayoutRenderer
          * `contract_response`: Typed contracts for ContractRenderer
        - `ErrorChunk`: Graceful error with recovery hints

    registry:
        Schema registration utilities.
        - `@agent_event`: Decorator to inject schemas into OpenAPI
        - `inject_schemas_to_openapi()`: App startup hook

Frontend Integration:
    Run `npm run codegen` to generate TypeScript types and Zod schemas
    from these Pydantic models via Orval + OpenAPI.

See Also:
    - `.cursor/rules/project-rules/schema-registry.mdc`: Full documentation
"""

from vestry.presentation.schemas.accounts import (
    AccountResponse,
    AccountUpdateRequest,
    AccountUpdateResponse,
)
from vestry.presentation.schemas.agents import (
    ChatStreamRequest,
    ChatStreamResponseV3,
    ExecutionMetadata,
    IntentInfo,
)
from vestry.presentation.schemas.beancount import QueryRequest, QueryResponse
from vestry.presentation.schemas.contracts import (
    RESPONSE_TYPE_WIDGETS,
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
    get_widget_spec,
)
from vestry.presentation.schemas.quant import (
    Anomalies,
    AssetClass,
    BurnRate,
    CashFlowItem,
    DuplicateTransaction,
    ExpenseSpike,
    FinancialStructure,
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

# Transactions (Daily Bookkeeping)
from vestry.presentation.schemas.transactions import (
    AccountOption,
    AccountsForTypeResponse,
    AllAccountsResponse,
    CategoriesListResponse,
    CategoryResponse,
    TransactionCreateRequest,
    TransactionCreateResponse,
    TransactionDeleteResponse,
    TransactionListResponse,
    TransactionResponse,
    TransactionUpdateRequest,
)

# Piggy Banks (Virtual Savings)
from vestry.presentation.schemas.piggy_banks import (
    PiggyBankCreateRequest,
    PiggyBankCreateResponse,
    PiggyBankDeleteResponse,
    PiggyBankEventResponse,
    PiggyBankEventsResponse,
    PiggyBankListResponse,
    PiggyBankMoneyRequest,
    PiggyBankResponse,
    PiggyBankUpdateRequest,
)

# Registry (for app.py injection)
from vestry.presentation.schemas.registry import (
    agent_event,
    inject_schemas_to_openapi,
)

__all__ = [
    # Accounts
    "AccountResponse",
    "AccountUpdateRequest",
    "AccountUpdateResponse",
    # Agents
    "ChatStreamRequest",
    "ChatStreamResponseV3",
    "ExecutionMetadata",
    "IntentInfo",
    # Beancount
    "QueryRequest",
    "QueryResponse",
    # Contracts
    "ChatContractResponse",
    "ComplianceAudit",
    "DeepContextFramework",
    "EligibilityItem",
    "ExecutionStep",
    "GeneralAdviceResponse",
    "get_widget_spec",
    "IntentType",
    "MonetaryAmount",
    "QuantitativeImpact",
    "RESPONSE_TYPE_WIDGETS",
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
    "FinancialStructure",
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
    # Transactions (Daily Bookkeeping)
    "AccountOption",
    "AccountsForTypeResponse",
    "AllAccountsResponse",
    "CategoriesListResponse",
    "CategoryResponse",
    "TransactionCreateRequest",
    "TransactionCreateResponse",
    "TransactionDeleteResponse",
    "TransactionListResponse",
    "TransactionResponse",
    "TransactionUpdateRequest",
    # Piggy Banks (Virtual Savings)
    "PiggyBankCreateRequest",
    "PiggyBankCreateResponse",
    "PiggyBankDeleteResponse",
    "PiggyBankEventResponse",
    "PiggyBankEventsResponse",
    "PiggyBankListResponse",
    "PiggyBankMoneyRequest",
    "PiggyBankResponse",
    "PiggyBankUpdateRequest",
    # Registry
    "agent_event",
    "inject_schemas_to_openapi",
]
