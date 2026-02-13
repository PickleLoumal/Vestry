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
    ledger_id: str | None = None
    category: str | None = None
    source_account: str | None = None
    destination_account: str | None = None
    source_type: str | None = None
    destination_type: str | None = None
    tags: list[str] = field(default_factory=list)
    external_id: str | None = None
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
            source_account=self.source_account,
            destination_account=self.destination_account,
            source_type=self.source_type,
            destination_type=self.destination_type,
            tags=self.tags.copy(),
            external_id=self.external_id,
            created_at=self.created_at,
        )

    def __str__(self) -> str:
        """Human-readable representation."""
        return f"{self.date} | {self.transaction_type.value} | {self.currency} {self.amount} | {self.description}"
