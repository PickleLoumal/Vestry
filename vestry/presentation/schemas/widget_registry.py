"""
Widget Registry - Version-aware Widget Catalog.

This registry provides:
1. Widget type -> Schema mapping
2. Version metadata for forward compatibility
3. Fallback widget definitions for graceful degradation

Usage:
    from vestry.presentation.schemas.widget_registry import WIDGET_REGISTRY, get_widget_schema

    # Get schema for a widget type
    schema = get_widget_schema("stat_card")

    # Check if widget is supported in a version
    is_supported = is_widget_supported("trend_chart", protocol_version="1.0")
"""

from __future__ import annotations

from typing import Any, TypedDict

from vestry.presentation.schemas.widgets import (
    BarChartWidget,
    LineChartWidget,
    MarkdownWidget,
    OnboardingWidget,
    PieChartWidget,
    StatCardWidget,
    SystemErrorWidget,
    TableWidget,
    TacticalOptionsWidget,
    WarningBannerWidget,
    WidgetBase,
)


class WidgetRegistryEntry(TypedDict):
    """Registry entry for a widget type."""

    since_version: str
    """Protocol version when this widget was introduced."""

    schema: type[WidgetBase]
    """Pydantic schema class for this widget."""

    fallback: str | None
    """Widget type to use as fallback for older clients. None = no fallback."""

    description: str
    """Human-readable description of the widget."""


# =============================================================================
# Widget Registry
# =============================================================================

WIDGET_REGISTRY: dict[str, WidgetRegistryEntry] = {
    # -------------------------------------------------------------------------
    # Core Widgets (v1.0)
    # -------------------------------------------------------------------------
    "stat_card": {
        "since_version": "1.0",
        "schema": StatCardWidget,
        "fallback": None,
        "description": "Single numeric value with optional trend indicator",
    },
    "pie_chart": {
        "since_version": "1.0",
        "schema": PieChartWidget,
        "fallback": None,
        "description": "Proportional breakdown as pie/donut chart",
    },
    "bar_chart": {
        "since_version": "1.0",
        "schema": BarChartWidget,
        "fallback": None,
        "description": "Time series or comparison as bar chart",
    },
    "line_chart": {
        "since_version": "1.0",
        "schema": LineChartWidget,
        "fallback": "bar_chart",  # Can degrade to bar chart
        "description": "Trend line chart for time series data",
    },
    "table": {
        "since_version": "1.0",
        "schema": TableWidget,
        "fallback": None,
        "description": "Tabular data display",
    },
    "markdown": {
        "since_version": "1.0",
        "schema": MarkdownWidget,
        "fallback": None,
        "description": "Markdown text content",
    },
    "tactical_options": {
        "since_version": "1.0",
        "schema": TacticalOptionsWidget,
        "fallback": "markdown",  # Can degrade to markdown list
        "description": "List of actionable recommendations",
    },
    "system_error": {
        "since_version": "1.0",
        "schema": SystemErrorWidget,
        "fallback": None,
        "description": "Error state with recovery guidance",
    },
    "onboarding": {
        "since_version": "1.0",
        "schema": OnboardingWidget,
        "fallback": None,
        "description": "New user onboarding guidance",
    },
    "warning_banner": {
        "since_version": "1.0",
        "schema": WarningBannerWidget,
        "fallback": None,
        "description": "Warning banner for partial data",
    },
    # -------------------------------------------------------------------------
    # Future Widgets (v1.1+) - Placeholders
    # -------------------------------------------------------------------------
    # "trend_chart": {
    #     "since_version": "1.1",
    #     "schema": TrendChartWidget,  # Not yet implemented
    #     "fallback": "bar_chart",
    #     "description": "Advanced trend chart with projections",
    # },
    # "gauge": {
    #     "since_version": "1.1",
    #     "schema": GaugeWidget,
    #     "fallback": "stat_card",
    #     "description": "Gauge/speedometer for progress metrics",
    # },
}


# =============================================================================
# Registry Functions
# =============================================================================


def get_widget_schema(widget_type: str) -> type[WidgetBase] | None:
    """
    Get the Pydantic schema for a widget type.

    Args:
        widget_type: Widget type identifier (e.g., "stat_card")

    Returns:
        Pydantic schema class or None if not found
    """
    entry = WIDGET_REGISTRY.get(widget_type)
    return entry["schema"] if entry else None


def get_widget_fallback(widget_type: str) -> str | None:
    """
    Get the fallback widget type for unsupported widgets.

    Args:
        widget_type: Widget type identifier

    Returns:
        Fallback widget type or None if no fallback defined
    """
    entry = WIDGET_REGISTRY.get(widget_type)
    return entry["fallback"] if entry else None


def is_widget_supported(widget_type: str, protocol_version: str = "1.0") -> bool:
    """
    Check if a widget type is supported in a given protocol version.

    Args:
        widget_type: Widget type identifier
        protocol_version: Protocol version to check against

    Returns:
        True if widget is supported in the given version
    """
    entry = WIDGET_REGISTRY.get(widget_type)
    if not entry:
        return False

    # Parse versions as floats for comparison
    try:
        widget_version = float(entry["since_version"])
        check_version = float(protocol_version)
        return widget_version <= check_version
    except ValueError:
        return False


def get_all_widget_types() -> list[str]:
    """Get all registered widget types."""
    return list(WIDGET_REGISTRY.keys())


def get_widgets_for_version(protocol_version: str = "1.0") -> list[str]:
    """
    Get all widget types supported in a given protocol version.

    Args:
        protocol_version: Protocol version to check

    Returns:
        List of supported widget types
    """
    return [
        widget_type
        for widget_type in WIDGET_REGISTRY
        if is_widget_supported(widget_type, protocol_version)
    ]


def validate_widget(widget_data: dict[str, Any]) -> tuple[bool, str | None]:
    """
    Validate a widget data dict against its schema.

    Args:
        widget_data: Widget data dictionary with "widget" key

    Returns:
        Tuple of (is_valid, error_message)
    """
    widget_type = widget_data.get("widget")
    if not widget_type:
        return False, "Missing 'widget' field"

    schema = get_widget_schema(widget_type)
    if not schema:
        return False, f"Unknown widget type: {widget_type}"

    try:
        schema.model_validate(widget_data)
        return True, None
    except Exception as e:
        return False, str(e)


# =============================================================================
# Widget Type Mapping (for codegen)
# =============================================================================

# TypeScript-compatible widget type union
WIDGET_TYPE_UNION = " | ".join(f'"{wt}"' for wt in WIDGET_REGISTRY.keys())

# Export for Orval/codegen
WIDGET_TYPES_FOR_CODEGEN = {
    "widget_types": list(WIDGET_REGISTRY.keys()),
    "protocol_version": "1.0",
    "total_widgets": len(WIDGET_REGISTRY),
}

