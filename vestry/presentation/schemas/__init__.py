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

Frontend Integration:
    Run `npm run codegen` to generate TypeScript types and Zod schemas
    from these Pydantic models via Orval + OpenAPI.

See Also:
    - `.cursor/rules/project-rules/schema-registry.mdc`: Full documentation
"""

from vestry.presentation.schemas.accounts import (
    AccountArchiveResponse,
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
    InstallmentListResponse,
    InstallmentPayRequest,
    InstallmentPayResponse,
    InstallmentPreviewRequest,
    InstallmentPreviewResponse,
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
from vestry.presentation.schemas.quant import (
    Anomalies,
    AssetClass,
    BurnRate,
    CashFlowItem,
    DuplicateReviewGroup,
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
    "AccountArchiveResponse",
    "AccountCreateRequest",
    "AccountCreateResponse",
    "AccountDeleteResponse",
    # Transactions (Daily Bookkeeping)
    "AccountOption",
    "AccountPreviewResponse",
    "AccountPreviewTransaction",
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
    "DuplicateReviewGroup",
    "ExecutionMetadata",
    "ExpenseSpike",
    "FinancialStructure",
    # Goals
    "GoalCreateRequest",
    "GoalGuardrail",
    "GoalListResponse",
    "GoalMetricOperator",
    "GoalMetricTarget",
    "GoalMutationResponse",
    "GoalPriority",
    "GoalResponse",
    "GoalScopeType",
    "GoalStatus",
    "GoalUpdateRequest",
    # Installments
    "InstallmentAutoPostItem",
    "InstallmentAutoPostResponse",
    "InstallmentCreateRequest",
    "InstallmentListResponse",
    "InstallmentPayRequest",
    "InstallmentPayResponse",
    "InstallmentPreviewRequest",
    "InstallmentPreviewResponse",
    "InstallmentResponse",
    "InstallmentUpdateRequest",
    "IntentInfo",
    # Ledgers
    "LedgerCreateRequest",
    "LedgerDeleteResponse",
    "LedgerListResponse",
    "LedgerResponse",
    "LedgerUpdateRequest",
    "MonteCarloPath",
    "MonteCarloResult",
    "NetWorth",
    "QuantData",
    "QuantMeta",
    "QuantMetrics",
    "Rebalancing",
    "RebalancingTarget",
    # Contracts
    "ResponseType",
    "ShockCase",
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
]
