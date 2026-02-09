"""
Guardian Verification Models.

Data structures for the two-layer verification engine:
- Layer 1 (Deterministic): Regex extraction + numeric matching
- Layer 2 (LLM): Semantic verification for unmatched claims

These models flow: Guardian -> API -> Frontend -> CitationText annotation.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ExtractedNumber(BaseModel):
    """A number extracted from rendered text by the normalizer."""

    text: str = Field(description="Exact substring in source text, e.g. '245 万'")
    value: float = Field(description="Normalized numeric value, e.g. 2_450_000.0")
    unit: str | None = Field(
        default=None,
        description="Detected unit: 'HKD', 'USD', '%', 'months', etc.",
    )
    start: int = Field(description="Char offset (start) in source text")
    end: int = Field(description="Char offset (end) in source text")


class GroundTruthEntry(BaseModel):
    """
    A single ground-truth data point from Quant or Scout.

    The verification engine matches extracted numbers against these entries.
    """

    label: str = Field(
        description="Human-readable label, e.g. 'Net Worth', 'AAPL Price'",
    )
    value: float = Field(description="Canonical numeric value, e.g. 2_450_000.0")
    display_value: str = Field(
        description="Formatted display string, e.g. 'HKD 2,450,000'",
    )
    source: Literal["quant", "calc", "scout"] = Field(
        description="Data origin for provenance tracking",
    )
    unit: str | None = Field(
        default=None,
        description="Unit for compatibility matching: 'HKD', '%', 'months', etc.",
    )
    reference_id: int | None = Field(
        default=None,
        description="Links to DataReference.id for citation cross-ref",
    )


class VerifiedClaim(BaseModel):
    """
    A verified number in the rendered markdown.

    `text` is the **displayed text substring** (markdown formatting stripped),
    so it matches what CitationText sees in the DOM.
    """

    text: str = Field(
        description="Exact substring in rendered text, e.g. '245 万'",
    )
    label: str = Field(
        description="Ground truth label, e.g. 'Net Worth'",
    )
    ground_truth: float | str = Field(
        description="Canonical value from ground truth registry",
    )
    source: Literal["quant", "calc", "scout"] = Field(
        description="Data origin",
    )
    match_type: Literal["exact", "fuzzy", "semantic", "corrected"] = Field(
        description="How the match was established. 'corrected' means the claimed value was replaced with computed value.",
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Match confidence (1.0 for exact, lower for fuzzy/semantic)",
    )
    reference_id: int | None = Field(
        default=None,
        description="Links to DataReference.id",
    )
    tooltip: str = Field(
        description="Hover tooltip text, e.g. 'Source: Quant ledger | HKD 2,450,000'",
    )
    claimed_value: float | None = Field(
        default=None,
        description="Original claimed value (only set when match_type='corrected')",
    )


class VerificationMap(BaseModel):
    """
    Complete verification result for a markdown response.

    Returned by Guardian.verify() and sent to the frontend
    for the visual annotation engine.
    """

    claims: list[VerifiedClaim] = Field(default_factory=list)
    total_numbers_found: int = Field(
        description="Total numeric substrings extracted from text",
    )
    total_verified: int = Field(
        description="Numbers matched against ground truth",
    )
    total_unverified: int = Field(
        description="Numbers with no ground truth match",
    )
    verification_time_ms: int = Field(
        description="Wall-clock time for verification in milliseconds",
    )
    layer_used: str = Field(
        default="deterministic",
        description="Which verification layers were invoked (e.g. 'llm+deterministic', 'llm+deterministic+secondary')",
    )
