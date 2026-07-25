"""
Cash flow entity.

Represents periodic cash flow data.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from vestry.domain.financial_metrics import SavingsRate


@dataclass
class CashFlowItem:
    """
    Cash flow item for a specific period.

    Represents income, expenses, and net cash flow for a time period.
    """

    period: str  # e.g., "2024-01", "2024-Q1", "2024"
    income: Decimal
    expense: Decimal

    @property
    def net(self) -> Decimal:
        """Calculate net cash flow (income - expense)."""
        return self.income - self.expense

    @property
    def savings_rate_ratio(self) -> float | None:
        """Return savings as a fraction of income (for example, 0.2)."""
        return SavingsRate.from_flows(
            net=float(self.net), income=float(self.income)
        ).ratio

    @property
    def savings_rate_percent(self) -> float | None:
        """Return savings as percentage points (for example, 20.0)."""
        return SavingsRate.from_flows(
            net=float(self.net), income=float(self.income)
        ).percent

    def is_positive(self) -> bool:
        """Check if cash flow is positive (surplus)."""
        return self.net > 0

    def is_negative(self) -> bool:
        """Check if cash flow is negative (deficit)."""
        return self.net < 0
