"""
BasePresenter - Abstract Base Class for SDUI Presenters.

All presenters inherit from this class and implement render().
Provides common utilities for building widget responses.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from vestry.presentation.schemas.widgets import (
    AnyWidget,
    MarkdownWidget,
    Section,
    SectionLayout,
    SourceLinksWidget,
    StatCardWidget,
    WidgetResponse,
)

if TYPE_CHECKING:
    from vestry.agents.quant.models import QuantReport, SpendingSimulationReport
    from vestry.domain.health import DataHealthReport


class BasePresenter(ABC):
    """
    Abstract base class for all SDUI presenters.

    Subclasses implement render() to convert Quant data and Strategist output
    into a WidgetResponse with appropriate layout.

    Attributes:
        quant_data: The QuantReport or SpendingSimulationReport
        strategist_output: Optional semantic output from Strategist
        health: Optional DataHealthReport for warnings
    """

    def __init__(
        self,
        quant_data: QuantReport | SpendingSimulationReport | None = None,
        strategist_output: dict[str, Any] | None = None,
        health: DataHealthReport | None = None,
    ):
        self.quant_data = quant_data
        self.strategist_output = strategist_output or {}
        self.health = health

    @abstractmethod
    def render(self) -> WidgetResponse:
        """
        Generate the WidgetResponse.

        Must be implemented by all concrete presenters.

        Returns:
            WidgetResponse with layout and widgets
        """
        ...

    # =========================================================================
    # Helper Methods
    # =========================================================================

    def _create_response(
        self,
        sections: list[Section],
        include_warning: bool = True,
    ) -> WidgetResponse:
        """
        Create a WidgetResponse with standard metadata.

        Args:
            sections: List of layout sections
            include_warning: Whether to include health warning if present

        Returns:
            Complete WidgetResponse
        """
        warning = None
        if include_warning and self.health:
            warning = self.health.get_warning_message()

        # Include quant_data in metadata for frontend to extract metrics
        metadata: dict[str, Any] = {}
        if self.quant_data:
            # Convert quant_data to dict format for frontend consumption
            if hasattr(self.quant_data, "model_dump"):
                quant_dict = self.quant_data.model_dump()
            elif hasattr(self.quant_data, "dict"):
                quant_dict = self.quant_data.dict()
            else:
                quant_dict = dict(self.quant_data) if hasattr(self.quant_data, "__dict__") else {}
            metadata["quant_data"] = quant_dict

        return WidgetResponse(
            protocol_version="1.0",
            layout=SectionLayout(sections=sections),
            health_warning=warning,
            metadata=metadata,
        )

    def _section(
        self,
        id: str,
        widgets: list[AnyWidget],
        layout: str = "column",
        title: str | None = None,
    ) -> Section:
        """Create a section with widgets."""
        return Section(
            id=id,
            title=title,
            layout=layout,  # type: ignore
            widgets=widgets,
        )

    def _row_section(self, id: str, widgets: list[AnyWidget]) -> Section:
        """Create a horizontal row of widgets."""
        return self._section(id, widgets, layout="row")

    def _stat_card(
        self,
        title: str,
        value: float | str,
        unit: str | None = None,
        trend: str | None = None,
        status: str | None = None,
    ) -> StatCardWidget:
        """Create a stat card widget."""
        return StatCardWidget(
            title=title,
            value=value,
            unit=unit,
            trend=trend,  # type: ignore
            status=status,  # type: ignore
        )

    def _markdown(self, content: str, title: str | None = None) -> MarkdownWidget:
        """Create a markdown widget."""
        return MarkdownWidget(title=title, content=content)

    def _get_analysis_summary(self) -> str:
        """Extract analysis summary from strategist output."""
        return self.strategist_output.get("analysis_summary", "")

    def _get_tactical_options(self) -> list[str]:
        """Extract tactical options from strategist output."""
        return self.strategist_output.get("tactical_options", [])

    def _get_source_urls(self) -> list[str]:
        """Extract source URLs from strategist output."""
        return self.strategist_output.get("source_urls", [])

    def _sources_section(self) -> Section | None:
        """
        Create a sources section if Scout provided URLs.
        
        Returns:
            Section with SourceLinksWidget, or None if no sources.
        """
        source_urls = self._get_source_urls()
        if source_urls:
            return Section(
                id="sources",
                layout="full",
                widgets=[SourceLinksWidget(title="Sources", urls=source_urls)],
            )
        return None

    def _format_currency(self, value: float, currency: str = "HKD") -> str:
        """Format a number as currency string."""
        if value >= 1_000_000:
            return f"{currency} {value / 1_000_000:.1f}M"
        elif value >= 1_000:
            return f"{currency} {value / 1_000:.0f}K"
        else:
            return f"{currency} {value:,.0f}"

    def _format_months(self, months: float | str) -> str:
        """Format months value, handling infinity."""
        if isinstance(months, str):
            if months.lower() in ("inf", "infinity", "∞"):
                return "∞"
            return months
        if months >= 9999:
            return "∞"
        if months >= 24:
            return f"{months / 12:.1f}y"
        return f"{months:.1f}"

