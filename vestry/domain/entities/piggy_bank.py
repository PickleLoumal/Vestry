"""
PiggyBank entity.

Represents a virtual savings goal linked to an asset account.
In double-entry bookkeeping, piggy banks are virtual allocations
of existing account balances - they don't create real transactions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Self


@dataclass(frozen=True)
class PiggyBankLinkedAccount:
    """A funding account attached to a savings goal."""

    id: str
    name: str
    include_ledger_balance: bool = False


@dataclass
class PiggyBankEvent:
    """
    A single event in a piggy bank's history.

    Represents money being added to or removed from a piggy bank.
    """

    id: str
    amount: Decimal
    currency: str
    date: date
    piggy_bank_id: str
    piggy_bank_name: str
    transaction_journal_id: str | None = None  # Linked transaction if any
    created_at: datetime | None = None

    def is_deposit(self) -> bool:
        """Check if this event adds money to the piggy bank."""
        return self.amount > 0

    def is_withdrawal(self) -> bool:
        """Check if this event removes money from the piggy bank."""
        return self.amount < 0


@dataclass
class PiggyBank:
    """
    Virtual savings goal entity.

    A piggy bank is a way to virtually "earmark" money in an asset account
    for a specific savings goal. It doesn't create real transactions -
    it's just a label on existing money.

    Attributes:
        id: Unique ledger identifier.
        name: Human-readable name (e.g., "Travel Fund", "Emergency Savings").
        account_id: ID of the primary linked asset account (first in linked_accounts).
        account_name: Name of the primary linked asset account.
        linked_accounts: All funding accounts for this goal (same currency).
        currency_code: Currency of the piggy bank.
        target_amount: Optional target savings goal.
        current_amount: Amount currently allocated to this piggy bank.
        percentage: Progress towards target (0-100), None if no target.
        left_to_save: Amount remaining to reach target.
        save_per_month: Suggested monthly savings to reach target.
        start_date: When to start saving (optional).
        target_date: When to reach the goal (optional).
        notes: Additional notes or description.
        active: Whether the piggy bank is active.
        order: Display order among piggy banks.
        object_group_id: Optional grouping with other piggy banks.
        object_group_title: Name of the group if any.
        created_at: When the piggy bank was created.
        updated_at: When the piggy bank was last updated.
    """

    id: str
    name: str
    account_id: str
    account_name: str
    currency_code: str
    current_amount: Decimal
    linked_accounts: list[PiggyBankLinkedAccount] = field(default_factory=list)
    target_amount: Decimal | None = None
    target_currency: str | None = None
    percentage: float | None = None
    left_to_save: Decimal | None = None
    save_per_month: Decimal | None = None
    start_date: date | None = None
    target_date: date | None = None
    notes: str | None = None
    active: bool = True
    order: int = 0
    object_group_id: str | None = None
    object_group_title: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    events: list[PiggyBankEvent] = field(default_factory=list)

    def is_complete(self) -> bool:
        """Check if the savings goal has been reached."""
        if self.target_amount is None:
            return False
        return self.current_amount >= self.target_amount

    def remaining_amount(self) -> Decimal | None:
        """Calculate remaining amount to reach the target."""
        if self.target_amount is None:
            return None
        return max(Decimal("0"), self.target_amount - self.current_amount)

    def progress_percentage(self) -> float:
        """Calculate progress as a percentage (0-100)."""
        if self.target_amount is None or self.target_amount <= 0:
            return 0.0
        return min(100.0, float(self.current_amount / self.target_amount * 100))

    def can_add_amount(self, amount: Decimal, account_balance: Decimal) -> bool:
        """
        Check if a given amount can be added to this piggy bank.

        The piggy bank total cannot exceed the linked account balance.
        """
        return (self.current_amount + amount) <= account_balance

    def with_amount(self, new_amount: Decimal) -> Self:
        """Return a new piggy bank with updated current amount."""
        return PiggyBank(
            id=self.id,
            name=self.name,
            account_id=self.account_id,
            account_name=self.account_name,
            currency_code=self.currency_code,
            current_amount=new_amount,
            linked_accounts=list(self.linked_accounts),
            target_amount=self.target_amount,
            target_currency=self.target_currency,
            percentage=(
                None
                if self.target_amount is None
                else float(new_amount / self.target_amount * 100)
            ),
            left_to_save=(
                None
                if self.target_amount is None
                else max(Decimal("0"), self.target_amount - new_amount)
            ),
            save_per_month=self.save_per_month,
            start_date=self.start_date,
            target_date=self.target_date,
            notes=self.notes,
            active=self.active,
            order=self.order,
            object_group_id=self.object_group_id,
            object_group_title=self.object_group_title,
            created_at=self.created_at,
            updated_at=self.updated_at,
            events=self.events.copy(),
        )

    def __str__(self) -> str:
        """Human-readable representation."""
        target = (
            f" / {self.currency_code} {self.target_amount}"
            if self.target_amount
            else ""
        )
        return f"{self.name}: {self.currency_code} {self.current_amount}{target}"
