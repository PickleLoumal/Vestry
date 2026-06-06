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

    contracts:
        Response type enums for output tool selection.

    streaming:
        Agent event chunks for NDJSON streaming.
        - `LogChunk`: Agent activity updates (Anti-Dopamine UX)
        - `ProgressChunk`: Multi-step operation progress
        - `ResultChunk`: Final markdown payload with source URLs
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
    AccountCreateRequest,
    AccountCreateResponse,
    AccountDeleteResponse,
    AccountPreviewResponse,
    AccountPreviewTransaction,
    AccountResponse,
    AccountUpdateRequest,
    AccountUpdateResponse,
)
from vestry.presentation.schemas.agents import (
    ChatMention,
    ChatStreamRequest,
    ChatStreamResponseV3,
    ExecutionMetadata,
    IntentInfo,
)
from vestry.presentation.schemas.budgets import (
    BudgetComparisonItem,
    BudgetComparisonResponse,
    BudgetDeleteResponse,
    BudgetListResponse,
    BudgetPlanCategoryAllocation,
    BudgetPlanCategoryItem,
    BudgetPlanResponse,
    BudgetPlanSaveRequest,
    BudgetPlanTagAllocation,
    BudgetPlanTagItem,
    BudgetResponse,
    BudgetUpsertRequest,
)
from vestry.presentation.schemas.contracts import ResponseType
from vestry.presentation.schemas.goals import (
    GoalCreateRequest,
    GoalGuardrail,
    GoalListResponse,
    GoalMetricOperator,
    GoalMetricTarget,
    GoalMutationResponse,
    GoalPriority,
    GoalResponse,
    GoalScopeType,
    GoalStatus,
    GoalUpdateRequest,
)
from vestry.presentation.schemas.installments import (
    InstallmentAutoPostItem,
    InstallmentAutoPostResponse,
    InstallmentCreateRequest,
    InstallmentDeleteResponse,
    InstallmentListResponse,
    InstallmentPayRequest,
    InstallmentPayResponse,
    InstallmentResponse,
    InstallmentUpdateRequest,
)
from vestry.presentation.schemas.ledgers import (
    LedgerCreateRequest,
    LedgerDeleteResponse,
    LedgerListResponse,
    LedgerResponse,
    LedgerUpdateRequest,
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

# Registry (for app.py injection)
from vestry.presentation.schemas.registry import (
    agent_event,
    inject_schemas_to_openapi,
)

# Streaming (Agent Events - auto-registered to OpenAPI)
from vestry.presentation.schemas.streaming import (
    ErrorChunk,
    LogChunk,
    ProgressChunk,
    ResultChunk,
    StreamChunk,
)
from vestry.presentation.schemas.subscriptions import (
    SubscriptionAutoPostItem,
    SubscriptionAutoPostResponse,
    SubscriptionAutoPostRunRequest,
    SubscriptionCreateRequest,
    SubscriptionDeleteResponse,
    SubscriptionListResponse,
    SubscriptionResponse,
    SubscriptionUpdateRequest,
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
    TransactionParseRequest,
    TransactionParseResponse,
    TransactionResponse,
    TransactionUpdateRequest,
)

__all__ = [
    "AccountCreateRequest",
    "AccountCreateResponse",
    "AccountDeleteResponse",
    "AccountPreviewResponse",
    "AccountPreviewTransaction",
    # Transactions (Daily Bookkeeping)
    "AccountOption",
    # Accounts
    "AccountResponse",
    "AccountUpdateRequest",
    "AccountUpdateResponse",
    "AccountsForTypeResponse",
    "AllAccountsResponse",
    # Quant
    "Anomalies",
    "AssetClass",
    # Budgets
    "BudgetComparisonItem",
    "BudgetComparisonResponse",
    "BudgetDeleteResponse",
    "BudgetListResponse",
    "BudgetPlanCategoryAllocation",
    "BudgetPlanCategoryItem",
    "BudgetPlanResponse",
    "BudgetPlanSaveRequest",
    "BudgetPlanTagAllocation",
    "BudgetPlanTagItem",
    "BudgetResponse",
    "BudgetUpsertRequest",
    "BurnRate",
    "CashFlowItem",
    "CategoriesListResponse",
    "CategoryResponse",
    # Agents
    "ChatMention",
    "ChatStreamRequest",
    "ChatStreamResponseV3",
    "DuplicateTransaction",
    # Streaming (Agent Events)
    "ErrorChunk",
    "ExecutionMetadata",
    "ExpenseSpike",
    "FinancialStructure",
    # Installments
    "InstallmentAutoPostItem",
    "InstallmentAutoPostResponse",
    "InstallmentCreateRequest",
    "InstallmentDeleteResponse",
    "InstallmentListResponse",
    "InstallmentPayRequest",
    "InstallmentPayResponse",
    "InstallmentResponse",
    "InstallmentUpdateRequest",
    "IntentInfo",
    # Ledgers
    "LedgerCreateRequest",
    "LedgerDeleteResponse",
    "LedgerListResponse",
    "LedgerResponse",
    "LedgerUpdateRequest",
    "LogChunk",
    "MonteCarloPath",
    "MonteCarloResult",
    "NetWorth",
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
    "ProgressChunk",
    "QuantData",
    "QuantMeta",
    "QuantMetrics",
    "Rebalancing",
    "RebalancingTarget",
    # Contracts
    "ResponseType",
    "ResultChunk",
    "ShockCase",
    "StreamChunk",
    # Subscriptions
    "SubscriptionAutoPostItem",
    "SubscriptionAutoPostResponse",
    "SubscriptionAutoPostRunRequest",
    "SubscriptionCreateRequest",
    "SubscriptionDeleteResponse",
    "SubscriptionListResponse",
    "SubscriptionResponse",
    "SubscriptionUpdateRequest",
    "SurvivalRunway",
    "TransactionCreateRequest",
    "TransactionCreateResponse",
    "TransactionDeleteResponse",
    "TransactionListResponse",
    "TransactionParseRequest",
    "TransactionParseResponse",
    "TransactionResponse",
    "TransactionUpdateRequest",
    # Registry
    "agent_event",
    "inject_schemas_to_openapi",
]
