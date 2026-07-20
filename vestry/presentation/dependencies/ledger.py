"""Actor-scoped ledger repository dependencies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from vestry.application.services.credit_card_payment import CreditCardPaymentService
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user


def get_account_repository(
    current_user: CurrentUser = Depends(get_current_user),
) -> LedgerAccountRepository:
    return LedgerAccountRepository(owner_user_id=current_user.actor)


def get_account_reconciliation_service(
    current_user: CurrentUser = Depends(get_current_user),
) -> AccountReconciliationService:
    return AccountReconciliationService(owner_user_id=current_user.actor)


def get_credit_card_statement_repository(
    current_user: CurrentUser = Depends(get_current_user),
) -> CreditCardStatementRepository:
    return CreditCardStatementRepository(owner_user_id=current_user.actor)


def get_credit_card_payment_service(
    current_user: CurrentUser = Depends(get_current_user),
) -> CreditCardPaymentService:
    return CreditCardPaymentService(owner_user_id=current_user.actor)


def get_budget_repository(
    current_user: CurrentUser = Depends(get_current_user),
) -> LedgerBudgetRepository:
    return LedgerBudgetRepository(owner_user_id=current_user.actor)


def get_category_repository(
    current_user: CurrentUser = Depends(get_current_user),
) -> LedgerCategoryRepository:
    return LedgerCategoryRepository(owner_user_id=current_user.actor)


def get_subscription_repository(
    current_user: CurrentUser = Depends(get_current_user),
) -> LedgerSubscriptionRepository:
    return LedgerSubscriptionRepository(owner_user_id=current_user.actor)


def get_transaction_repository(
    current_user: CurrentUser = Depends(get_current_user),
) -> LedgerTransactionRepository:
    return LedgerTransactionRepository(owner_user_id=current_user.actor)


AccountRepositoryDep = Annotated[
    LedgerAccountRepository,
    Depends(get_account_repository),
]
AccountReconciliationServiceDep = Annotated[
    AccountReconciliationService,
    Depends(get_account_reconciliation_service),
]
CreditCardStatementRepositoryDep = Annotated[
    CreditCardStatementRepository,
    Depends(get_credit_card_statement_repository),
]
CreditCardPaymentServiceDep = Annotated[
    CreditCardPaymentService,
    Depends(get_credit_card_payment_service),
]
BudgetRepositoryDep = Annotated[
    LedgerBudgetRepository,
    Depends(get_budget_repository),
]
CategoryRepositoryDep = Annotated[
    LedgerCategoryRepository,
    Depends(get_category_repository),
]
SubscriptionRepositoryDep = Annotated[
    LedgerSubscriptionRepository,
    Depends(get_subscription_repository),
]
TransactionRepositoryDep = Annotated[
    LedgerTransactionRepository,
    Depends(get_transaction_repository),
]
