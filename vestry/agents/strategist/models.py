"""
agents/strategist/models.py
Strategist Agent Input/Output Data Contracts.

v2.1 Update: Added citation support for x.ai integration.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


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
