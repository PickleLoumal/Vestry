"""
Domain Entities - Rich Business Models.

Pure Python data structures representing core business concepts.
Following the Rich Domain Model pattern, entities can contain business logic
but must remain free of external dependencies.

Classes:
    Transaction:
        A single financial transaction with amount, date, category, and metadata.
        Supports multi-currency operations.

    Portfolio:
        Collection of assets with aggregation methods for net worth calculation.

    Asset:
        Individual asset with type classification (cash, stock, bond, real_estate).

    AssetClass:
        Enumeration of asset classification types for portfolio allocation.

    CashFlowItem:
        Monthly income/expense summary used for burn rate and runway calculations.

    PiggyBank:
        Virtual savings goal linked to an asset account.
        Represents earmarked money without creating real transactions.

    PiggyBankEvent:
        A single deposit or withdrawal event in a piggy bank's history.

Note:
    All entities use `@dataclass` for automatic `__init__`, `__repr__`, and equality.
    Validation is intentionally minimal here - Pydantic validation happens at the
    Presentation layer boundary.
"""

from vestry.domain.entities.asset import Asset, AssetClass
from vestry.domain.entities.cash_flow import CashFlowItem
from vestry.domain.entities.piggy_bank import (
    PiggyBank,
    PiggyBankEvent,
    PiggyBankLinkedAccount,
)
from vestry.domain.entities.portfolio import Portfolio
from vestry.domain.entities.transaction import Transaction

__all__ = [
    "Asset",
    "AssetClass",
    "CashFlowItem",
    "PiggyBank",
    "PiggyBankEvent",
    "PiggyBankLinkedAccount",
    "Portfolio",
    "Transaction",
]
