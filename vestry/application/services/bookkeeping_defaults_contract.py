"""Strict model-visible contract for bookkeeping-history suggestions."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from jsonschema import Draft202012Validator
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from vestry.ledger.currencies import normalize_currency_code
from vestry.temporal_types import BusinessDate
from vestry.vql.parameters import Observation

BookkeepingConfidence = Literal["none", "low", "medium", "high"]
BookkeepingMatchStrategy = Literal[
    "none",
    "text_similarity",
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


_MATCH_INPUT = {
    "anyOf": [
        {"required": ["query"], "properties": {"query": {"type": "string", "pattern": r"\S"}}},
        {
            "required": ["amount", "currency"],
            "properties": {key: {"not": {"type": "null"}} for key in ("amount", "currency")},
        },
    ]
}
_match_input_validator = Draft202012Validator(_MATCH_INPUT)


class TransactionDefaults(Observation):
    """Match a description, a same-currency amount, or both against booking history."""

    model_config = ConfigDict(json_schema_extra=_MATCH_INPUT)

    query: str = Field(
        default="",
        description="Description to match. Omit for a same-currency amount search.",
    )
    amount: Decimal | None = Field(
        default=None, description="Amount to compare with historical rows in currency."
    )
    currency: Annotated[str, AfterValidator(normalize_currency_code)] | None = Field(
        default=None,
        description="ISO 4217 currency of amount. Amount matching requires both.",
    )
    tags: list[str] | None = None
    transaction_type: Literal["expense", "income", "transfer"] | None = None

    @model_validator(mode="after")
    def matching_input(self):
        if not _match_input_validator.is_valid(self.model_dump(mode="json")):
            raise ValueError("Pass query with the description to match, or pass amount and currency together")
        return self


class BookkeepingRankedAccount(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    count: int = Field(ge=0)
    score: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description="Share of matched vote weight for history-based account rankings.",
    )


class BookkeepingRankedCategory(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    id: str = Field(min_length=1)
    name: str
    path: str
    count: int = Field(ge=0)
    score: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description=(
            "Share of matched vote weight, or lexical similarity for a category "
            "profile. Model choices carry the selected category probability."
        ),
    )


class BookkeepingMatchedTransaction(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    transaction_id: str = Field(min_length=1)
    budget_tag: str | None = None
    description: str
    amount: str
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    date: BusinessDate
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
    top_accounts: list[BookkeepingRankedAccount]
    top_categories: list[BookkeepingRankedCategory]
    suggested_tags: list[str]
    suggested_title: str | None
    title_confidence: BookkeepingConfidence
    recent_matches: list[BookkeepingMatchedTransaction]
    matched_transaction_ids: list[str]
    description_signal: str
    overall_score: float | None = Field(ge=0, le=1)
    matched_terms: list[str]
    candidate_source: BookkeepingCandidateSource
    tag_confidence: BookkeepingConfidence
    ledger_id: str = Field(min_length=1)
    as_of: BusinessDate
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
        return self


def validate_bookkeeping_defaults_result(payload: Any) -> dict[str, Any]:
    return BookkeepingDefaultsResult.model_validate(payload).model_dump(mode="json")


__all__ = [
    "BookkeepingCandidateSource",
    "BookkeepingConfidence",
    "BookkeepingDefaultsResult",
    "BookkeepingMatchStrategy",
    "validate_bookkeeping_defaults_result",
]
