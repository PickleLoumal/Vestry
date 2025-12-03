"""
Repository interfaces.

Define contracts for data access without specifying implementation details.
"""

from __future__ import annotations

from abc import abstractmethod
from datetime import date
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from vestry.domain.entities import Transaction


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

