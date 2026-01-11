"""
agents/strategist/models.py
Strategist Agent Input/Output Data Contracts.

v4.0 Architecture:
- Removed display_intent (UI decisions now driven by taxonomy.output_schema)
- Strategist only generates content, not UI routing decisions
- Single output model: StrategistOutput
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


class StrategistOutput(BaseModel):
    """
    Strategist output - content only, no UI decisions.

    v4.0 Architecture:
    - UI routing is determined by taxonomy.output_schema, NOT by Strategist
    - Strategist generates content based on the output_schema it receives
    - No display_intent field - Presenter uses output_schema directly

    Fields:
    1. analysis_summary: Executive summary (length varies by output_schema)
    2. detailed_analysis: CFO Decision Memo (for TACTICAL_ACTION/SIMULATION_MATRIX)
    3. tactical_options: Actionable recommendations (2-4 items)
    4. risk_level: Risk assessment for decision queries
    5. data_highlights: Key metrics for Presenter to render
    6. source_citations: Citations from Scout search results
    """

    analysis_summary: str = Field(
        ...,
        description="Executive summary (one sentence for simple, 2-3 for complex)",
    )

    detailed_analysis: str | None = Field(
        default=None,
        description="CFO Decision Memo for complex queries (TACTICAL_ACTION/SIMULATION_MATRIX)",
    )

    tactical_options: list[str] = Field(
        default_factory=list,
        description="Actionable recommendations (2-4 items)",
    )

    risk_level: Literal["low", "medium", "high"] | None = Field(
        default=None,
        description="Risk assessment for decision queries",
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
