"""Strict model-visible contract for bookkeeping-history suggestions."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

BookkeepingConfidence = Literal["none", "low", "medium", "high"]
BookkeepingMatchStrategy = Literal[
    "none",
    "text_similarity",
    "tag_similarity",
    "amount_only_fallback",
    "amount_only",
    "category_profile",
    "jev_choice",
]
BookkeepingCandidateSource = Literal[
    "none",
    "recent_rows",
    "expanded_history",
    "category_profile",
    "model_canonical",
]


class BookkeepingRankedAccount(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    count: int = Field(ge=0)
    score: float | None = Field(default=None, ge=0, le=1)


class BookkeepingRankedCategory(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    id: str = Field(min_length=1)
    name: str
    path: str
    count: int = Field(ge=0)
    score: float | None = Field(default=None, ge=0, le=1)


class BookkeepingMatchedTransaction(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    transaction_id: str = Field(min_length=1)
    description: str
    amount: str
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    date: str
    score: float | None = Field(default=None, ge=0, le=1)
    source_account_id: str | None = None
    source_account: str | None = None
    category_id: str | None = None
    category_path: str | None = None
    matched_terms: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_financial_fields(self) -> BookkeepingMatchedTransaction:
        amount = Decimal(self.amount)
        if not amount.is_finite():
            raise ValueError("bookkeeping match amount must be finite")
        date.fromisoformat(self.date)
        return self


class BookkeepingDefaultsResult(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    summary: str = Field(min_length=1)
    confidence: BookkeepingConfidence
    top_account_confidence: BookkeepingConfidence
    top_category_confidence: BookkeepingConfidence
    match_count: int = Field(ge=0)
    match_basis: BookkeepingMatchStrategy
    top_account: BookkeepingRankedAccount | None
    top_category: BookkeepingRankedCategory | None
    top_accounts: list[BookkeepingRankedAccount]
    top_categories: list[BookkeepingRankedCategory]
    suggested_tags: list[str]
    suggested_title: str | None
    title_confidence: BookkeepingConfidence
    recent_matches: list[BookkeepingMatchedTransaction]
    matched_transaction_ids: list[str]
    description_signal: str
    match_strategy: BookkeepingMatchStrategy
    overall_score: float | None = Field(ge=0, le=1)
    top_account_score: float | None = Field(ge=0, le=1)
    top_category_score: float | None = Field(ge=0, le=1)
    matched_terms: list[str]
    candidate_source: BookkeepingCandidateSource
    tag_confidence: BookkeepingConfidence
    ledger_id: str = Field(min_length=1)
    as_of: str
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_revision: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_provenance_frontier(self) -> BookkeepingDefaultsResult:
        date.fromisoformat(self.as_of)
        if len(set(self.matched_transaction_ids)) != len(self.matched_transaction_ids):
            raise ValueError(
                "bookkeeping match frontier contains duplicate transactions"
            )
        if self.match_count != len(self.matched_transaction_ids):
            raise ValueError(
                "bookkeeping match_count differs from its transaction frontier"
            )
        frontier = set(self.matched_transaction_ids)
        if any(item.transaction_id not in frontier for item in self.recent_matches):
            raise ValueError(
                "bookkeeping recent match is outside its transaction frontier"
            )
        account_ids = [item.id for item in self.top_accounts]
        if len(set(account_ids)) != len(account_ids):
            raise ValueError("bookkeeping account ranking contains duplicate ids")
        category_ids = [item.id for item in self.top_categories]
        if len(set(category_ids)) != len(category_ids):
            raise ValueError("bookkeeping category ranking contains duplicate ids")
        if any(item.count > self.match_count for item in self.top_accounts):
            raise ValueError("bookkeeping account votes exceed the match frontier")
        if any(item.count > self.match_count for item in self.top_categories):
            raise ValueError("bookkeeping category votes exceed the match frontier")
        if self.top_account != (self.top_accounts[0] if self.top_accounts else None):
            raise ValueError("bookkeeping top account does not match its ranking")
        if self.top_category != (
            self.top_categories[0] if self.top_categories else None
        ):
            raise ValueError("bookkeeping top category does not match its ranking")
        return self


class BookkeepingDefaultsMaterializedResult(BookkeepingDefaultsResult):
    """Runtime-owned evidence envelope for a validated bookkeeping result."""

    evidence: list[dict[str, Any]]
    tool_name: Literal["bookkeeping_suggest_defaults"]


def validate_bookkeeping_defaults_result(payload: Any) -> dict[str, Any]:
    return BookkeepingDefaultsResult.model_validate(payload).model_dump(mode="json")


def bookkeeping_defaults_output_schema() -> dict[str, Any]:
    return BookkeepingDefaultsResult.model_json_schema()


def validate_bookkeeping_defaults_materialized_result(
    payload: Any,
) -> dict[str, Any]:
    return BookkeepingDefaultsMaterializedResult.model_validate(payload).model_dump(
        mode="json"
    )


def bookkeeping_defaults_materialized_output_schema() -> dict[str, Any]:
    return BookkeepingDefaultsMaterializedResult.model_json_schema()


__all__ = [
    "BookkeepingCandidateSource",
    "BookkeepingConfidence",
    "BookkeepingDefaultsMaterializedResult",
    "BookkeepingDefaultsResult",
    "BookkeepingMatchStrategy",
    "bookkeeping_defaults_materialized_output_schema",
    "bookkeeping_defaults_output_schema",
    "validate_bookkeeping_defaults_materialized_result",
    "validate_bookkeeping_defaults_result",
]
