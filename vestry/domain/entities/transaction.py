"""
Transaction entity.

Represents a financial transaction with business rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Self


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

    def with_category(self, category: str) -> Self:
        """Return a new transaction with updated category."""
        return Transaction(
            id=self.id,
            amount=self.amount,
            currency=self.currency,
            transaction_type=self.transaction_type,
            date=self.date,
            description=self.description,
            category=category,
            category_id=self.category_id,
            category_name=self.category_name,
            category_path=self.category_path,
            category_icon_key=self.category_icon_key,
            source_account=self.source_account,
            destination_account=self.destination_account,
            source_account_id=self.source_account_id,
            destination_account_id=self.destination_account_id,
            source_account_type=self.source_account_type,
            destination_account_type=self.destination_account_type,
            tags=self.tags.copy(),
            external_id=self.external_id,
            journal_entry_id=self.journal_entry_id,
            entry_kind=self.entry_kind,
            subscription_id=self.subscription_id,
            subscription_name=self.subscription_name,
            subscription_source_url=self.subscription_source_url,
            subscription_icon_key=self.subscription_icon_key,
            subscription_icon_url=self.subscription_icon_url,
            original_amount=self.original_amount,
            original_currency=self.original_currency,
            settled_amount=self.settled_amount,
            settled_currency=self.settled_currency,
            executed_fx_rate=self.executed_fx_rate,
            fx_fee_amount=self.fx_fee_amount,
            fx_fee_currency=self.fx_fee_currency,
            fx_rate_source=self.fx_rate_source,
            reference_fx_rate=self.reference_fx_rate,
            reference_fx_rate_source=self.reference_fx_rate_source,
            fx_gain_loss_amount=self.fx_gain_loss_amount,
            fx_gain_loss_currency=self.fx_gain_loss_currency,
            exclude_from_budget=self.exclude_from_budget,
            exclude_from_ei=self.exclude_from_ei,
            created_at=self.created_at,
        )

    def __str__(self) -> str:
        """Human-readable representation."""
        return (
            f"{self.date} | {self.transaction_type.value} | "
            f"{self.currency} {self.amount} | {self.description}"
        )
