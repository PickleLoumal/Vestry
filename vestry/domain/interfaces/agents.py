"""
Agent Interfaces (Protocols).

Define abstract contracts for all agents to enable:
1. Dependency Inversion (DIP) - depend on abstractions, not concretions
2. Testability - easy mocking for unit tests
3. Substitutability - swap implementations without changing consumers

Following Clean Architecture: Domain layer knows nothing about Infrastructure.

The public chat runtime is defined by ``vestry.runtime`` and owned by the
Vestry Loop. This module contains specialist-agent dependencies only; it does
not define a second presentation streaming protocol.
"""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from vestry.agents.quant.models import DeepScanWindow, QuantReport
    from vestry.attribution.contracts import AttributedAnswer
    from vestry.attribution.validation import AttributionValidationReport


class IQuantAgent(Protocol):
    """
    Interface for the Quant Agent.

    Responsibilities:
    - Internal ledger analysis (PostgreSQL)
    - Stable financial metrics computation
    """

    @abstractmethod
    async def perform_deep_scan(
        self,
        cash_flow_months: DeepScanWindow = ...,
        account_id: str | None = None,
        account_activity_days: int = 30,
        tag: str | None = None,
        overview_anchor_date: str | None = None,
        overview_range_start: str | None = None,
        as_of: str | date | None = None,
    ) -> QuantReport:
        """Read one canonical financial snapshot and its stable metrics."""
        ...


class IGuardianAgent(Protocol):
    """
    Interface for the Guardian Agent.

    Responsibilities:
    - Rule-based financial sanity checks
    - Deterministic answer-to-evidence contract validation
    """

    @abstractmethod
    def verify_expense_summary(self, summary_rows: list[tuple[str, str]]) -> list[str]:
        """
        Verify expense summary data for anomalies.

        Args:
            summary_rows: List of (account, amount) tuples.

        Returns:
            List of warning messages.
        """
        ...

    @abstractmethod
    def validate(
        self,
        answer: AttributedAnswer,
        *,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> AttributionValidationReport:
        """Validate an already explicit attributed answer without guessing links."""
        ...
