"""
Repository interfaces.

Define contracts for data access without specifying implementation details.
"""

from __future__ import annotations

from abc import abstractmethod
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from vestry.domain.entities import PiggyBank, PiggyBankEvent, Transaction


class ITransactionRepository(Protocol):
    """
    Interface for transaction data access.

    Implementations may use Firefly III API, CSV files, databases, etc.
    """

    @abstractmethod
    async def get_all(
        self,
        limit: int = 500,
        max_pages: int = 20,
    ) -> list[Transaction]:
        """
        Fetch all transactions with pagination.

        Args:
            limit: Maximum records per page.
            max_pages: Maximum number of pages to fetch.

        Returns:
            List of Transaction entities.
        """
        ...

    @abstractmethod
    async def get_by_date_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[Transaction]:
        """
        Fetch transactions within a date range.

        Args:
            start_date: Start of date range (inclusive).
            end_date: End of date range (inclusive).

        Returns:
            List of Transaction entities within the range.
        """
        ...

    @abstractmethod
    async def get_page(
        self,
        page: int,
        limit: int = 50,
    ) -> tuple[list[Transaction], int]:
        """
        Fetch a single page of transactions.

        Args:
            page: Page number (1-indexed).
            limit: Records per page.

        Returns:
            Tuple of (transactions, total_count).
        """
        ...


class IBeancountRepository(Protocol):
    """
    Interface for Beancount ledger operations.

    Provides access to double-entry accounting queries.
    """

    @abstractmethod
    async def get_entries_text(
        self,
        transactions: list[Transaction],
    ) -> str:
        """
        Convert transactions to Beancount text format.

        Args:
            transactions: List of Transaction entities.

        Returns:
            Beancount-formatted ledger text.
        """
        ...

    @abstractmethod
    async def query(
        self,
        bql: str,
        ledger_text: str,
    ) -> tuple[list[str], list[list[str]]]:
        """
        Execute a BQL (Beancount Query Language) query.

        Args:
            bql: The BQL query string.
            ledger_text: The Beancount ledger text to query.

        Returns:
            Tuple of (headers, rows) where rows are string-formatted values.
        """
        ...


class IPiggyBankRepository(Protocol):
    """
    Interface for piggy bank (virtual savings) data access.

    Piggy banks are virtual allocations of existing account balances.
    They don't create real transactions - just earmark money for goals.
    """

    @abstractmethod
    async def get_all(self) -> list[PiggyBank]:
        """
        Fetch all piggy banks.

        Returns:
            List of PiggyBank entities.
        """
        ...

    @abstractmethod
    async def get_by_id(self, piggy_bank_id: str) -> PiggyBank | None:
        """
        Fetch a single piggy bank by ID.

        Args:
            piggy_bank_id: The piggy bank ID.

        Returns:
            PiggyBank entity or None if not found.
        """
        ...

    @abstractmethod
    async def get_by_account(self, account_id: str) -> list[PiggyBank]:
        """
        Fetch all piggy banks linked to an account.

        Args:
            account_id: The asset account ID.

        Returns:
            List of PiggyBank entities linked to the account.
        """
        ...

    @abstractmethod
    async def create(
        self,
        name: str,
        account_id: str,
        target_amount: Decimal | None = None,
        current_amount: Decimal | None = None,
        start_date: date | None = None,
        target_date: date | None = None,
        notes: str | None = None,
        object_group_title: str | None = None,
    ) -> PiggyBank | None:
        """
        Create a new piggy bank.

        Args:
            name: Name of the savings goal.
            account_id: ID of the linked asset account.
            target_amount: Optional target amount to save.
            current_amount: Initial amount (default 0).
            start_date: When to start saving.
            target_date: Target date to reach the goal.
            notes: Additional notes.
            object_group_title: Group name for organizing piggy banks.

        Returns:
            Created PiggyBank entity or None if failed.
        """
        ...

    @abstractmethod
    async def update(
        self,
        piggy_bank_id: str,
        name: str | None = None,
        target_amount: Decimal | None = None,
        current_amount: Decimal | None = None,
        start_date: date | None = None,
        target_date: date | None = None,
        notes: str | None = None,
        active: bool | None = None,
        object_group_title: str | None = None,
    ) -> PiggyBank | None:
        """
        Update an existing piggy bank.

        Args:
            piggy_bank_id: ID of the piggy bank to update.
            Other args: Fields to update (None means no change).

        Returns:
            Updated PiggyBank entity or None if failed.
        """
        ...

    @abstractmethod
    async def delete(self, piggy_bank_id: str) -> bool:
        """
        Delete a piggy bank.

        Args:
            piggy_bank_id: ID of the piggy bank to delete.

        Returns:
            True if deleted successfully.
        """
        ...

    @abstractmethod
    async def add_money(
        self,
        piggy_bank_id: str,
        amount: Decimal,
    ) -> PiggyBank | None:
        """
        Add money to a piggy bank.

        This is a virtual operation - it doesn't create a transaction,
        just increases the earmarked amount.

        Args:
            piggy_bank_id: ID of the piggy bank.
            amount: Amount to add (positive number).

        Returns:
            Updated PiggyBank entity or None if failed.
        """
        ...

    @abstractmethod
    async def remove_money(
        self,
        piggy_bank_id: str,
        amount: Decimal,
    ) -> PiggyBank | None:
        """
        Remove money from a piggy bank.

        This is a virtual operation - it doesn't create a transaction,
        just decreases the earmarked amount.

        Args:
            piggy_bank_id: ID of the piggy bank.
            amount: Amount to remove (positive number).

        Returns:
            Updated PiggyBank entity or None if failed.
        """
        ...

    @abstractmethod
    async def get_events(self, piggy_bank_id: str) -> list[PiggyBankEvent]:
        """
        Get the history of events for a piggy bank.

        Args:
            piggy_bank_id: ID of the piggy bank.

        Returns:
            List of PiggyBankEvent entities.
        """
        ...
