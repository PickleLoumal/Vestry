"""
Pydantic Schemas - API Data Transfer Objects.

Request/Response models for all API endpoints. All schemas use
`ConfigDict(strict=True)` for strict type validation.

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
    AccountListResponse,
    AccountPreviewResponse,
    AccountPreviewTransaction,
    AccountResponse,
    AccountUpdateRequest,
    AccountUpdateResponse,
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
from vestry.presentation.schemas.goals import (
    GoalCreateRequest,
    GoalDefinitionRevisionRequest,
    GoalFactorCatalogResponse,
    GoalHealthSeriesResponse,
    GoalLifecycleState,
    GoalLifecycleTransitionRequest,
    GoalMetricSeriesResponse,
    GoalMutationResponse,
    GoalPortfolioResponse,
    GoalResponse,
)
from vestry.presentation.schemas.installments import (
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
    LedgerListResponse,
    LedgerResponse,
    LedgerUpdateRequest,
)
from vestry.presentation.schemas.subscriptions import (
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
    "AccountListResponse",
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
    "CategoriesListResponse",
    "CategoryResponse",
    # Goals
    "GoalCreateRequest",
    "GoalDefinitionRevisionRequest",
    "GoalFactorCatalogResponse",
    "GoalHealthSeriesResponse",
    "GoalLifecycleState",
    "GoalLifecycleTransitionRequest",
    "GoalMetricSeriesResponse",
    "GoalMutationResponse",
    "GoalPortfolioResponse",
    "GoalResponse",
    # Installments
    "InstallmentCreateRequest",
    "InstallmentListResponse",
    "InstallmentPayRequest",
    "InstallmentPayResponse",
    "InstallmentPreviewRequest",
    "InstallmentPreviewResponse",
    "InstallmentResponse",
    "InstallmentUpdateRequest",
    # Ledgers
    "LedgerListResponse",
    "LedgerResponse",
    "LedgerUpdateRequest",
    # Subscriptions
    "SubscriptionCreateRequest",
    "SubscriptionDeleteResponse",
    "SubscriptionListResponse",
    "SubscriptionResponse",
    "SubscriptionUpdateRequest",
    "TransactionCreateRequest",
    "TransactionCreateResponse",
    "TransactionDeleteResponse",
    "TransactionListResponse",
    "TransactionParseRequest",
    "TransactionParseResponse",
    "TransactionResponse",
    "TransactionUpdateRequest",
]
