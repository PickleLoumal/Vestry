"""
agents/strategist/models.py
Strategist Agent Input/Output Data Contracts.

v2.1 Update: Added citation support for x.ai integration.
v3.0 Update: Added SDUI semantic intent output format.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


# =============================================================================
# SDUI v3.0: Display Intent Enum
# =============================================================================

DisplayIntent = Literal[
    "show_single_metric",       # Single number (balance, runway)
    "show_expense_breakdown",   # Expense analysis with breakdown
    "show_income_breakdown",    # Income analysis with breakdown
    "show_cashflow_trend",      # Cash flow trend over time
    "show_simulation_result",   # Spending simulation result
    "show_tactical_advice",     # Complex decision with options
    "show_educational_content", # Concept explanation
    "show_error",               # Error state (used by Presenter)
]


class Citation(BaseModel):
    """Source citation for advice or analysis."""

    id: str = Field(description="Citation reference ID (e.g., '1', '2')")
    url: str = Field(description="Source URL")
    source_type: Literal["web", "x"] = Field(
        default="web",
        description="Source type: 'web' for websites, 'x' for X/Twitter",
    )
    text_snippet: str = Field(
        default="",
        description="Text snippet that was cited",
    )


class Assessment(BaseModel):
    """Financial health assessment sub-model"""

    cash_flow_status: Literal["SAFE", "MANAGEABLE", "STRAINED", "UNKNOWN"] = Field(
        ..., description="Cash flow health indicator"
    )
    runway_status: Literal["HEALTHY", "ADEQUATE", "TIGHT", "CRITICAL", "UNKNOWN"] = (
        Field(..., description="Survival runway health indicator")
    )
    recommendation: str = Field(..., description="Brief assessment conclusion")

    # Phase 3: Citation support
    recommendation_citations: list[Citation] = Field(
        default_factory=list,
        description="Citations supporting the recommendation",
    )


class TacticalOption(BaseModel):
    """A tactical option with optional citation support."""

    description: str = Field(description="Description of the tactical option")
    citations: list[Citation] = Field(
        default_factory=list,
        description="Citations supporting this option",
    )


class StrategistOutput(BaseModel):
    """Final payload delivered to the UI"""

    status: Literal["ok", "warning", "critical"] = Field(
        ..., description="Overall system alert level (Green/Yellow/Red)"
    )
    advice: str = Field(..., description="Main actionable advice (CFO Persona)")
    assessment: Assessment
    tactical_options: list[str] = Field(
        default_factory=list,
        description="Specific tactical options (e.g., 'Swap 20k HKD to JPY')",
    )

    # Phase 3: Enhanced tactical options with citations
    tactical_options_enhanced: list[TacticalOption] = Field(
        default_factory=list,
        description="Tactical options with citation support (use when x.ai search is enabled)",
    )

    # Phase 3: Advice citations
    advice_citations: list[Citation] = Field(
        default_factory=list,
        description="Citations supporting the main advice (from x.ai agent search)",
    )

    # Pass-through raw data (for debugging or detailed views)
    scout_data: dict[str, Any] | None = None
    quant_data: dict[str, Any] | None = None
    data_integrity_issues: list[str] = Field(default_factory=list)

    # Phase 3: Structured citation metadata
    citation_metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Metadata about citations (total_count, web_count, x_count)",
    )

    model_config = ConfigDict(extra="ignore")


# =============================================================================
# SDUI v3.0: Semantic Intent Output
# =============================================================================


class StrategistOutputV2(BaseModel):
    """
    SDUI v3.0 Strategist output with semantic intent.

    This model replaces the CFO-style verbose output with:
    1. display_intent: What UI to render (Presenter decides how)
    2. analysis_summary: One-sentence summary
    3. tactical_options: List of action items (optional)
    4. data_highlights: Key metrics for Presenter to use
    5. source_citations: Citations from Scout search results

    The LLM acts as a "precise data analyst", not a CFO giving advice.
    """

    display_intent: DisplayIntent = Field(
        ...,
        description="Semantic intent telling Presenter what to display",
    )

    analysis_summary: str = Field(
        ...,
        description="One-sentence analysis summary (NOT a paragraph)",
    )

    detailed_analysis: str | None = Field(
        default=None,
        description="Optional detailed analysis for complex queries",
    )

    tactical_options: list[str] = Field(
        default_factory=list,
        description="List of actionable options (max 3-5)",
    )

    risk_level: Literal["low", "medium", "high"] | None = Field(
        default=None,
        description="Risk level for decision-based queries",
    )

    data_highlights: dict[str, Any] = Field(
        default_factory=dict,
        description="Key metrics for Presenter. E.g., {'runway_months': 12, 'top_expense': 'Rent'}",
    )

    # Citation support (from Scout search)
    source_citations: list[Citation] = Field(
        default_factory=list,
        description="Citations from Scout search results to display as sources",
    )

    source_urls: list[str] = Field(
        default_factory=list,
        description="Direct source URLs for reference links",
    )

    # Metadata
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Confidence in the analysis (0-1)",
    )

    model_config = ConfigDict(extra="ignore")
