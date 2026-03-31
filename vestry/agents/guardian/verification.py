"""Guardian verification models for the deterministic fact-id pipeline."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from vestry.runtime import VerificationIssue, VerifiedClaim


class ExtractedNumber(BaseModel):
    """A number extracted from normalized answer text."""

    text: str = Field(description="Exact substring in source text, e.g. '245 万'")
    value: float = Field(description="Normalized numeric value, e.g. 2_450_000.0")
    unit: str | None = Field(
        default=None,
        description="Detected unit: 'HKD', 'USD', '%', 'months', etc.",
    )
    start: int = Field(description="Char offset (start) in source text")
    end: int = Field(description="Char offset (end) in source text")


class GroundTruthEntry(BaseModel):
    """One deterministic fact row prepared for numeric matching."""

    fact_id: str = Field(description="Stable `FactRow.id` join key")
    label: str = Field(description="Human-readable fact label")
    numeric_value: float | None = Field(
        default=None,
        description="Canonical numeric value when the fact is machine-readable",
    )
    display_value: str = Field(description="Display string for tooltips and replay")
    source: Literal["quant", "calc", "scout"] = Field(
        description="Fact provenance surface",
    )
    unit: str | None = Field(
        default=None,
        description="Compatibility unit for deterministic matching",
    )


class VerificationMap(BaseModel):
    """Deterministic Guardian verification output."""

    claims: list[VerifiedClaim] = Field(default_factory=list)
    issues: list[VerificationIssue] = Field(default_factory=list)
