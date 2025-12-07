"""
Agent request/response schemas.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DeepScanRequest(BaseModel):
    """Request schema for deep scan analysis."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        json_schema_extra={
            "example": {
                "portfolio": ["AAPL", "MSFT", "GOOGL"],
                "query": "Analyze my tech-heavy portfolio exposure",
            }
        },
    )

    portfolio: list[str] = Field(
        default_factory=list,
        description="List of portfolio tickers to analyze (e.g., ['AAPL', 'MSFT'])",
        max_length=50,
    )
    query: str = Field(
        default="Portfolio and macro watch",
        description="User query for Scout to determine analysis intent",
        min_length=1,
        max_length=1000,
    )


class ChatAnalysisRequest(BaseModel):
    """Request schema for chat-based spending analysis."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        json_schema_extra={
            "example": {
                "query": "Should I take a trip to Tokyo next month?",
                "proposed_expense": 50000.0,
                "expense_currency": "JPY",
                "portfolio_context": ["HKD", "USD", "JPY"],
            }
        },
    )

    query: str = Field(
        ...,
        description="User's scenario question (e.g., 'Should I take a trip to Tokyo?')",
        min_length=1,
        max_length=2000,
    )
    proposed_expense: float = Field(
        ...,
        gt=0,
        description="Amount of the proposed expense (must be positive)",
    )
    expense_currency: str = Field(
        default="HKD",
        description="Currency code for the expense (ISO 4217)",
        min_length=3,
        max_length=3,
        pattern=r"^[A-Z]{3}$",
    )
    portfolio_context: list[str] = Field(
        default_factory=lambda: ["HKD", "USD", "JPY"],
        description="List of currencies/tickers in user's portfolio",
        max_length=20,
    )


class ChatStreamRequest(BaseModel):
    """Request schema for generic chat streaming (v2.0)."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        json_schema_extra={
            "example": {
                "query": "How is my portfolio doing compared to inflation?",
            }
        },
    )

    query: str = Field(
        ...,
        description="User's question or command",
        min_length=1,
        max_length=4000,
    )
