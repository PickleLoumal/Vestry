"""
agents/strategist/models.py
Strategist Agent Input/Output Data Contracts.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Assessment(BaseModel):
    """Financial health assessment sub-model"""

    cash_flow_status: Literal["SAFE", "MANAGEABLE", "STRAINED", "UNKNOWN"] = Field(
        ..., description="Cash flow health indicator"
    )
    runway_status: Literal["HEALTHY", "ADEQUATE", "TIGHT", "CRITICAL", "UNKNOWN"] = (
        Field(..., description="Survival runway health indicator")
    )
    recommendation: str = Field(..., description="Brief assessment conclusion")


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

    # Pass-through raw data (for debugging or detailed views)
    scout_data: dict[str, Any] | None = None
    quant_data: dict[str, Any] | None = None
    data_integrity_issues: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="ignore")
