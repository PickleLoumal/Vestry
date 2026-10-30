"""
Transaction entity.

Represents a financial transaction with business rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Literal


class TransactionType(Enum):
    """Types of financial transactions."""

    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"
    INVESTMENT = "investment"


@dataclass
class Transaction:
    """
    Core transaction entity.

    Represents a single financial transaction with associated metadata.
    This is a Rich Domain Model - it contains behavior, not just data.
    """

    id: str
    amount: Decimal
    currency: str
    transaction_type: TransactionType
    date: date
    description: str
    journal_entry_id: str
    entry_kind: str
    notes: str | None = None
    ledger_id: str | None = None
    category: str | None = None
    category_id: str | None = None
    category_name: str | None = None
    category_path: str | None = None
    category_icon_key: str | None = None
    source_account: str | None = None
    destination_account: str | None = None
    source_account_id: str | None = None
    destination_account_id: str | None = None
    source_account_type: str | None = None
    destination_account_type: str | None = None
    tags: list[str] = field(default_factory=list)
    external_id: str | None = None
    installment_kind: Literal["charge", "fee", "adjustment"] | None = None
    installment_plan_id: str | None = None
    installment_source_plan_ids: list[str] = field(default_factory=list)
    installment_payment_number: int | None = None
    installment_payments_total: int | None = None
    subscription_id: str | None = None
    subscription_name: str | None = None
    subscription_source_url: str | None = None
    subscription_icon_key: str | None = None
    subscription_icon_url: str | None = None
    original_amount: Decimal | None = None
    original_currency: str | None = None
    settled_amount: Decimal | None = None
    settled_currency: str | None = None
    executed_fx_rate: Decimal | None = None
    fx_fee_amount: Decimal | None = None
    fx_fee_currency: str | None = None
    fx_rate_source: str | None = None
    reference_fx_rate: Decimal | None = None
    reference_fx_rate_source: str | None = None
    fx_gain_loss_amount: Decimal | None = None
    fx_gain_loss_currency: str | None = None
    exclude_from_budget: bool = False
    exclude_from_ei: bool = False
    created_at: datetime | None = None

    def is_expense(self) -> bool:
        """Check if this is an expense transaction."""
        return self.transaction_type == TransactionType.EXPENSE

    def is_income(self) -> bool:
        """Check if this is an income transaction."""
        return self.transaction_type == TransactionType.INCOME

    def is_transfer(self) -> bool:
        """Check if this is a transfer between accounts."""
        return self.transaction_type == TransactionType.TRANSFER

    def to_base_currency(self, exchange_rate: Decimal) -> Decimal:
        """Convert amount to base currency using given exchange rate."""
        return self.amount * exchange_rate

    def __str__(self) -> str:
        """Human-readable representation."""
        return (
            f"{self.date} | {self.transaction_type.value} | "
            f"{self.currency} {self.amount} | {self.description}"
        )
