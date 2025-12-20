"""
Data Health Report - Distinguishing Business States from System Failures.

This module provides a structured way to report the health of data sources,
enabling graceful degradation instead of binary circuit breaking.

Architecture:
- HEALTHY: All data sources operational, data is fresh
- PARTIAL: Some data sources failed, but core data available
- EMPTY: Data sources work, but user has no records (new user)
- UNAVAILABLE: Critical data sources completely failed

Usage:
    Quant returns (QuantReport, DataHealthReport) tuple.
    Pipeline routes based on health status to appropriate Presenter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class DataHealthStatus(str, Enum):
    """
    Health status of data retrieval.

    This is NOT an error enum - it represents business states.
    Even UNAVAILABLE is a valid state that should be rendered gracefully.
    """

    HEALTHY = "healthy"
    """All data sources returned valid data."""

    PARTIAL = "partial"
    """Some data sources failed, but core financial data is available."""

    EMPTY = "empty"
    """Data sources are working, but user has no transactions (new user)."""

    UNAVAILABLE = "unavailable"
    """Critical data sources (e.g., Firefly SQL) completely failed."""


@dataclass
class DataHealthReport:
    """
    Structured report of data health for Pipeline routing decisions.

    This object accompanies QuantReport to provide metadata about
    data quality and availability, enabling:
    1. Graceful degradation (show partial data with warnings)
    2. User guidance (onboarding for empty state)
    3. Error attribution (which source failed)

    Example:
        >>> report = DataHealthReport(
        ...     status=DataHealthStatus.PARTIAL,
        ...     available_sources=["firefly_sql"],
        ...     failed_sources=["plaid_api"],
        ...     missing_data_types=["investments"],
        ... )
        >>> if report.status == DataHealthStatus.PARTIAL:
        ...     # Render with warning banner
    """

    status: DataHealthStatus
    """Overall health status."""

    available_sources: list[str] = field(default_factory=list)
    """Data sources that returned successfully. E.g., ["firefly_sql", "yahoo_finance"]"""

    failed_sources: list[str] = field(default_factory=list)
    """Data sources that failed. E.g., ["plaid_api", "investment_broker"]"""

    missing_data_types: list[str] = field(default_factory=list)
    """Types of data that are missing. E.g., ["income", "investments", "recurring"]"""

    stale_data_warning: bool = False
    """True if data is older than 24 hours and may be outdated."""

    user_action_required: str | None = None
    """Action user should take. E.g., "connect_bank_account", "import_transactions"."""

    error_details: dict[str, Any] = field(default_factory=dict)
    """Technical error details for logging (not shown to user)."""

    @classmethod
    def healthy(cls, sources: list[str] | None = None) -> DataHealthReport:
        """Factory for healthy status."""
        return cls(
            status=DataHealthStatus.HEALTHY,
            available_sources=sources or ["firefly_sql"],
        )

    @classmethod
    def empty(cls, action_required: str = "import_transactions") -> DataHealthReport:
        """Factory for empty status (new user)."""
        return cls(
            status=DataHealthStatus.EMPTY,
            available_sources=["firefly_sql"],
            user_action_required=action_required,
        )

    @classmethod
    def partial(
        cls,
        available: list[str],
        failed: list[str],
        missing_types: list[str] | None = None,
    ) -> DataHealthReport:
        """Factory for partial success."""
        return cls(
            status=DataHealthStatus.PARTIAL,
            available_sources=available,
            failed_sources=failed,
            missing_data_types=missing_types or [],
        )

    @classmethod
    def unavailable(
        cls,
        failed_sources: list[str],
        error: str | None = None,
    ) -> DataHealthReport:
        """Factory for complete failure."""
        return cls(
            status=DataHealthStatus.UNAVAILABLE,
            failed_sources=failed_sources,
            user_action_required="check_connection",
            error_details={"error": error} if error else {},
        )

    def is_usable(self) -> bool:
        """Returns True if we have enough data to show something useful."""
        return self.status in (DataHealthStatus.HEALTHY, DataHealthStatus.PARTIAL)

    def needs_onboarding(self) -> bool:
        """Returns True if user needs to be guided through setup."""
        return self.status == DataHealthStatus.EMPTY

    def is_critical(self) -> bool:
        """Returns True if we should show an error state."""
        return self.status == DataHealthStatus.UNAVAILABLE

    def get_warning_message(self) -> str | None:
        """Generate user-friendly warning message for PARTIAL status."""
        if self.status != DataHealthStatus.PARTIAL:
            return None

        if self.failed_sources:
            sources = ", ".join(self.failed_sources)
            return f"Some data sources are unavailable: {sources}. Showing available data."

        if self.missing_data_types:
            types = ", ".join(self.missing_data_types)
            return f"Missing data for: {types}. Analysis may be incomplete."

        return "Some data may be incomplete."

