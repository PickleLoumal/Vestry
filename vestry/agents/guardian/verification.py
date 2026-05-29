"""Guardian verification models for the deterministic fact-id pipeline."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from vestry.runtime import VerificationIssue, VerifiedClaim

# `ExtractedNumber` now lives in an import-light leaf module shared with test
# harnesses. Re-exported here to preserve the historical import path
# (`vestry.agents.guardian.verification.ExtractedNumber`).
from vestry.utils.number_extraction import ExtractedNumber

__all__ = [
    "ExtractedNumber",
    "GroundTruthEntry",
    "VerificationMap",
    "VerifiedClaim",
]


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
