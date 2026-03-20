"""
Ledger repository implementations.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vestry.ledger.repositories.account import LedgerAccountRepository
    from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
    from vestry.ledger.repositories.budget import LedgerBudgetRepository
    from vestry.ledger.repositories.category import LedgerCategoryRepository
    from vestry.ledger.repositories.installment import LedgerInstallmentRepository
    from vestry.ledger.repositories.installment_confirmation import (
        LedgerInstallmentConfirmationRepository,
    )
    from vestry.ledger.repositories.ledger import LedgerRepository
    from vestry.ledger.repositories.piggy_bank import LedgerPiggyBankRepository
    from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
    from vestry.ledger.repositories.transaction import LedgerTransactionRepository

__all__ = [
    "LedgerAccountRepository",
    "LedgerAnalyticsRepository",
    "LedgerBudgetRepository",
    "LedgerCategoryRepository",
    "LedgerInstallmentConfirmationRepository",
    "LedgerInstallmentRepository",
    "LedgerRepository",
    "LedgerPiggyBankRepository",
    "LedgerSubscriptionRepository",
    "LedgerTransactionRepository",
]

_EXPORTS = {
    "LedgerAccountRepository": "vestry.ledger.repositories.account",
    "LedgerAnalyticsRepository": "vestry.ledger.repositories.analytics",
    "LedgerBudgetRepository": "vestry.ledger.repositories.budget",
    "LedgerCategoryRepository": "vestry.ledger.repositories.category",
    "LedgerInstallmentConfirmationRepository": "vestry.ledger.repositories.installment_confirmation",
    "LedgerInstallmentRepository": "vestry.ledger.repositories.installment",
    "LedgerRepository": "vestry.ledger.repositories.ledger",
    "LedgerPiggyBankRepository": "vestry.ledger.repositories.piggy_bank",
    "LedgerSubscriptionRepository": "vestry.ledger.repositories.subscription",
    "LedgerTransactionRepository": "vestry.ledger.repositories.transaction",
}


def __getattr__(name: str):
    module_name = _EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module_name), name)
    globals()[name] = value
    return value
