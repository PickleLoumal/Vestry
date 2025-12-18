"""
Beancount request/response schemas.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

# BQL query result cell type (Beancount query results are dynamically typed)
BQLCellValue = str | int | float | bool | None


class QueryRequest(BaseModel):
    """Request schema for BQL queries."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        json_schema_extra={
            "example": {
                "query": "SELECT account, sum(position) GROUP BY account",
                "limit": 500,
                "max_pages": 20,
                "use_cache": True,
            }
        },
    )

    query: str = Field(
        ...,
        description="BQL (Beancount Query Language) query string",
        min_length=1,
        max_length=2000,
        examples=["SELECT account, sum(position) GROUP BY account"],
    )
    limit: int = Field(
        default=500,
        ge=1,
        le=2000,
        description="Maximum records to fetch from Firefly per page for hydration",
    )
    max_pages: int = Field(
        default=20,
        ge=1,
        le=200,
        description="Maximum pages to fetch from Firefly for hydration",
    )
    use_cache: bool = Field(
        default=True,
        description="Use cached Beancount text when available (TTL: 120 seconds)",
    )


class QueryResponse(BaseModel):
    """Response schema for BQL queries."""

    model_config = ConfigDict(strict=True)

    headers: list[str] = Field(
        ...,
        description="Column headers from the query result",
    )
    rows: list[list[BQLCellValue]] = Field(
        ...,
        description="Query result rows (each row is a list of string-formatted values)",
    )
    generated_at: datetime = Field(
        ...,
        description="Timestamp when the result was generated (UTC)",
    )
    source: dict[str, str | int | bool] = Field(
        ...,
        description="Hydration source parameters used",
    )
