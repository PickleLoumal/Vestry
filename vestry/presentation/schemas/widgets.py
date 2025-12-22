"""
SDUI Widget Schemas - Atomic UI Components.

These are the building blocks for Server-Driven UI responses.
Presenters compose these widgets into layouts based on Strategist intent.

Architecture:
- WidgetBase: Common fields for all widgets
- Atomic Widgets: stat_card, pie_chart, bar_chart, table, markdown, etc.
- WidgetResponse: Final response with layout and health warning

Versioning:
- Each widget has a since_version for forward compatibility
- Frontend should gracefully degrade for unknown widget types
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


# =============================================================================
# Base Widget
# =============================================================================


class WidgetBase(BaseModel):
    """
    Base class for all SDUI widgets.

    All widgets must have:
    - widget: The widget type identifier
    - id: Unique identifier for React key and targeting
    """

    widget: str = Field(..., description="Widget type identifier")
    id: str = Field(
        default_factory=lambda: str(uuid4())[:8],
        description="Unique widget ID for React keys",
    )
    title: str | None = Field(default=None, description="Optional widget title")

    model_config = ConfigDict(extra="forbid")


# =============================================================================
# Atomic Widgets
# =============================================================================


class StatCardWidget(WidgetBase):
    """
    Single numeric value display with optional trend indicator.

    Use for: balance, runway, total expense, single KPI
    """

    widget: Literal["stat_card"] = "stat_card"
    value: float | str = Field(..., description="The primary value to display")
    unit: str | None = Field(default=None, description="Unit label (e.g., 'HKD', 'months')")
    subtitle: str | None = Field(default=None, description="Secondary text below value")
    trend: Literal["up", "down", "neutral"] | None = Field(
        default=None, description="Trend indicator arrow direction"
    )
    trend_value: str | None = Field(
        default=None, description="Trend change text (e.g., '+12%', '-5,000')"
    )
    status: Literal["ok", "warning", "critical"] | None = Field(
        default=None, description="Status color indicator"
    )


class PieChartWidget(WidgetBase):
    """
    Proportional breakdown as pie/donut chart.

    Use for: expense breakdown, asset allocation
    """

    widget: Literal["pie_chart"] = "pie_chart"
    data: list[dict[str, Any]] = Field(
        ..., description="Chart data: [{name, value, color?}]"
    )
    show_legend: bool = Field(default=True, description="Show legend below chart")
    donut: bool = Field(default=True, description="Render as donut (hole in center)")
    currency: str | None = Field(default=None, description="Currency for value formatting")


class BarChartWidget(WidgetBase):
    """
    Time series or comparison as bar chart.

    Use for: monthly cash flow, trend over time
    """

    widget: Literal["bar_chart"] = "bar_chart"
    data: list[dict[str, Any]] = Field(
        ..., description="Chart data: [{period, value, ...}]"
    )
    x_axis: str = Field(default="period", description="Key for X axis values")
    y_axis: str = Field(default="value", description="Key for Y axis values")
    bars: list[str] | None = Field(
        default=None, description="Multiple bar keys for grouped charts"
    )
    currency: str | None = Field(default=None, description="Currency for value formatting")


class LineChartWidget(WidgetBase):
    """
    Trend line chart for time series data.

    Use for: net worth over time, projection
    """

    widget: Literal["line_chart"] = "line_chart"
    data: list[dict[str, Any]] = Field(
        ..., description="Chart data: [{period, value, ...}]"
    )
    x_axis: str = Field(default="period", description="Key for X axis values")
    lines: list[str] = Field(default=["value"], description="Keys for line values")
    currency: str | None = Field(default=None, description="Currency for value formatting")


class TableWidget(WidgetBase):
    """
    Tabular data display.

    Use for: transaction list, detailed breakdown
    """

    widget: Literal["table"] = "table"
    columns: list[dict[str, str]] = Field(
        ..., description="Column definitions: [{key, label, align?}]"
    )
    rows: list[dict[str, Any]] = Field(..., description="Row data as list of dicts")
    max_rows: int | None = Field(default=10, description="Max rows to display initially")
    show_total: bool = Field(default=False, description="Show total row at bottom")


class MarkdownWidget(WidgetBase):
    """
    Markdown text content.

    Use for: analysis summary, explanations
    """

    widget: Literal["markdown"] = "markdown"
    content: str = Field(..., description="Markdown content to render")


class TacticalOptionsWidget(WidgetBase):
    """
    List of actionable recommendations.

    Use for: tactical advice, options to consider
    """

    widget: Literal["tactical_options"] = "tactical_options"
    options: list[dict[str, Any]] = Field(
        ..., description="Options: [{title, description, risk_level?, action?}]"
    )
    show_risk_badge: bool = Field(default=True, description="Show risk level badges")


class SystemErrorWidget(WidgetBase):
    """
    Error state with recovery guidance.

    Use for: data unavailable, connection errors
    """

    widget: Literal["system_error"] = "system_error"
    code: str = Field(..., description="Error code (e.g., DATA_UNAVAILABLE)")
    message: str = Field(..., description="User-friendly error message")
    action_required: str | None = Field(
        default=None, description="Action user should take"
    )
    action_label: str | None = Field(
        default=None, description="Button label for action"
    )
    action_href: str | None = Field(default=None, description="Link for action button")


class OnboardingWidget(WidgetBase):
    """
    New user onboarding guidance.

    Use for: empty state, first-time setup
    """

    widget: Literal["onboarding"] = "onboarding"
    steps: list[dict[str, str]] = Field(
        ..., description="Onboarding steps: [{title, description, status}]"
    )
    current_step: int = Field(default=0, description="Index of current step")
    cta_label: str | None = Field(default=None, description="Call-to-action button label")
    cta_href: str | None = Field(default=None, description="CTA link")


class WarningBannerWidget(WidgetBase):
    """
    Warning banner for partial data or stale data.

    Use for: PARTIAL health status warnings
    """

    widget: Literal["warning_banner"] = "warning_banner"
    message: str = Field(..., description="Warning message text")
    dismissible: bool = Field(default=True, description="Can user dismiss this?")


class SourceLinksWidget(WidgetBase):
    """
    Display source links/citations from Scout search.

    Use for: Showing references for advice or research results.
    """

    widget: Literal["source_links"] = "source_links"
    title: str = Field(default="Sources", description="Section title")
    urls: list[str] = Field(..., description="List of source URLs")


class TradeoffWidget(WidgetBase):
    """
    Trade-off analysis widget for spending decisions.

    Displays Bull Case (reasons TO proceed) and Bear Case (reasons NOT TO).
    Used for CFO-level decision analysis in simulation results.
    """

    widget: Literal["tradeoff"] = "tradeoff"
    verdict: Literal["approve", "caution", "reject"] = Field(
        ..., description="Overall recommendation verdict"
    )
    verdict_label: str = Field(..., description="Human-readable verdict (e.g., 'Approved', 'Caution', 'Rejected')")
    bull_factors: list[str] = Field(
        default_factory=list, description="Reasons TO proceed with the expense"
    )
    bear_factors: list[str] = Field(
        default_factory=list, description="Reasons NOT TO proceed with the expense"
    )
    # Key risk metrics for display
    concentration_pct: float | None = Field(
        default=None, description="What % of net worth is this expense?"
    )
    opportunity_cost: float | None = Field(
        default=None, description="Opportunity cost if invested instead"
    )
    runway_post: float | None = Field(
        default=None, description="Runway remaining after expense"
    )
    currency: str = Field(default="HKD", description="Currency for formatting")


# =============================================================================
# Widget Union Type
# =============================================================================

AnyWidget = (
    StatCardWidget
    | PieChartWidget
    | BarChartWidget
    | LineChartWidget
    | TableWidget
    | MarkdownWidget
    | TacticalOptionsWidget
    | SystemErrorWidget
    | OnboardingWidget
    | WarningBannerWidget
    | SourceLinksWidget
    | TradeoffWidget
)


# =============================================================================
# Layout Types
# =============================================================================


class Section(BaseModel):
    """
    Layout container for grouping widgets.

    Supports recursive nesting for complex layouts.
    """

    id: str = Field(..., description="Unique section ID")
    title: str | None = Field(default=None, description="Optional section header")
    layout: Literal["row", "column", "grid", "tabs", "full"] = Field(
        default="column", description="Layout mode for child widgets"
    )
    widgets: list["Section | AnyWidget"] = Field(
        default_factory=list, description="Child widgets or nested sections"
    )
    collapsed: bool = Field(default=False, description="Initially collapsed?")
    columns: int | None = Field(default=None, description="Grid columns (for layout=grid)")

    model_config = ConfigDict(extra="forbid")


class SectionLayout(BaseModel):
    """Top-level layout container."""

    sections: list[Section] = Field(
        default_factory=list, description="Top-level sections"
    )


# =============================================================================
# Final Response
# =============================================================================


class WidgetResponse(BaseModel):
    """
    Complete SDUI response with layout and metadata.

    This is the canonical response format for SDUI v2.
    """

    protocol_version: str = Field(
        default="1.0", description="SDUI protocol version for compatibility"
    )
    layout: SectionLayout = Field(..., description="Widget layout structure")
    health_warning: str | None = Field(
        default=None, description="Warning message from DataHealthReport"
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Additional metadata (timing, source, etc.)"
    )

    model_config = ConfigDict(extra="forbid")


# Enable forward references for recursive Section
Section.model_rebuild()

