"""
agents/strategist/models.py
Strategist Agent Input/Output Data Contracts.

v5.0 Architecture:
- Markdown-first output (no SDUI schemas)
- Strategist only generates content, not UI routing decisions
- Single output model: StrategistOutput
"""

from __future__ import annotations

from typing import Literal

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
    Strategist output - markdown-first content.

    v6.0 Architecture (Citation-Free):
    - Single markdown response (plain text, no inline citations)
    - Guardian handles post-hoc verification and citation injection
    - Source citations preserved for UI sources list
    """

    markdown: str = Field(
        ...,
        description="Full markdown response (citation-free, Guardian verifies post-hoc)",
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
