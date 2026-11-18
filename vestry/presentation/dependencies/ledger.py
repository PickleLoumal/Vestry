"""Actor-scoped ledger repository dependencies."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends

from vestry.application.services.credit_card_payment import CreditCardPaymentService
from vestry.application.services.ledger_read_context import ledger_read_context
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.market.tools import MarketDataProvider
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_market_data_engine


def get_account_repository(
    current_user: CurrentUser = Depends(get_current_user),
    market_data_provider: MarketDataProvider = Depends(get_market_data_engine),
) -> LedgerAccountRepository:
    return LedgerAccountRepository(
        market_data_provider=market_data_provider,
        owner_user_id=current_user.actor,
    )


def get_account_reconciliation_service(
    current_user: CurrentUser = Depends(get_current_user),
    market_data_provider: MarketDataProvider = Depends(get_market_data_engine),
) -> AccountReconciliationService:
    return AccountReconciliationService(
        market_data_provider=market_data_provider,
        owner_user_id=current_user.actor,
    )


def get_credit_card_statement_repository(
    current_user: CurrentUser = Depends(get_current_user),
) -> CreditCardStatementRepository:
    return CreditCardStatementRepository(owner_user_id=current_user.actor)


def get_credit_card_payment_service(
    current_user: CurrentUser = Depends(get_current_user),
    market_data_provider: MarketDataProvider = Depends(get_market_data_engine),
) -> CreditCardPaymentService:
    return CreditCardPaymentService(
        market_data_provider=market_data_provider,
        owner_user_id=current_user.actor,
    )


def get_budget_repository(
    current_user: CurrentUser = Depends(get_current_user),
    market_data_provider: MarketDataProvider = Depends(get_market_data_engine),
) -> LedgerBudgetRepository:
    return LedgerBudgetRepository(
        market_data_provider=market_data_provider,
        owner_user_id=current_user.actor,
    )


BudgetRepositoryDep = Annotated[
    LedgerBudgetRepository,
    Depends(get_budget_repository),
]


async def get_budget_read_repository(
    repo: BudgetRepositoryDep,
) -> AsyncIterator[LedgerBudgetRepository]:
    async with ledger_read_context():
        yield repo


def get_category_repository(
    current_user: CurrentUser = Depends(get_current_user),
) -> LedgerCategoryRepository:
    return LedgerCategoryRepository(owner_user_id=current_user.actor)


def get_subscription_repository(
    current_user: CurrentUser = Depends(get_current_user),
    market_data_provider: MarketDataProvider = Depends(get_market_data_engine),
) -> LedgerSubscriptionRepository:
    return LedgerSubscriptionRepository(
        market_data_provider=market_data_provider,
        owner_user_id=current_user.actor,
    )


def get_transaction_repository(
    current_user: CurrentUser = Depends(get_current_user),
    market_data_provider: MarketDataProvider = Depends(get_market_data_engine),
) -> LedgerTransactionRepository:
    return LedgerTransactionRepository(
        market_data_provider=market_data_provider,
        owner_user_id=current_user.actor,
    )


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
BudgetReadRepositoryDep = Annotated[
    LedgerBudgetRepository, Depends(get_budget_read_repository)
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
