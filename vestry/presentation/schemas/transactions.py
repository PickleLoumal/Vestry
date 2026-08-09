"""
Transaction schemas for daily bookkeeping.

Defines request/response models for transaction CRUD operations.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vestry.ledger.currencies import normalize_currency_code
from vestry.ledger.tag_query import normalize_transaction_tags_for_write

# =============================================================================
# Request Schemas
# =============================================================================


class TransactionCreateRequest(BaseModel):
    """Request schema for creating a transaction."""

    # Note: strict=False for request schemas to allow JSON type coercion
    # (float -> Decimal, string -> date)
    model_config = ConfigDict(strict=False, populate_by_name=True, extra="forbid")

    transaction_type: Annotated[
        Literal["expense", "income", "transfer"],
        Field(
            alias="type", description="Transaction type: expense, income, or transfer"
        ),
    ]
    amount: Annotated[Decimal, Field(gt=0, description="Transaction amount (positive)")]
    currency: str | None = Field(
        default=None,
        min_length=3,
        max_length=3,
        description="Account currency for a same-currency write",
    )
    entry_kind: str | None = Field(
        default=None,
        description="Journal entry kind for journal-backed writes",
    )
    original_amount: Decimal | None = Field(
        default=None,
        gt=0,
        description="Original foreign/billing amount before settlement",
    )
    original_currency: str | None = Field(default=None, min_length=3, max_length=3)
    settled_amount: Decimal | None = Field(
        default=None,
        gt=0,
        description="Settled account-currency amount recorded on postings",
    )
    settled_currency: str | None = Field(default=None, min_length=3, max_length=3)
    executed_fx_rate: Decimal | None = Field(
        default=None,
        gt=0,
        description="Executed settlement FX rate",
    )
    fx_fee_amount: Decimal | None = Field(
        default=None,
        ge=0,
        description="Optional FX fee/spread amount in account currency",
    )
    fx_fee_currency: str | None = Field(default=None, min_length=3, max_length=3)
    fx_rate_source: str | None = Field(
        default=None,
        max_length=64,
        description="Source used for executed FX settlement",
    )
    description: Annotated[str, Field(min_length=1, max_length=500)]
    transaction_date: Annotated[
        date_type,
        Field(alias="date", description="Transaction date"),
    ]
    source_account_id: Annotated[str, Field(description="Source account ID")]
    destination_account_id: str | None = Field(
        default=None,
        description="Destination account ID (optional, used for transfers)",
    )
    category_id: str | None = Field(
        default=None, description="Leaf category ID (optional)"
    )
    tags: list[str] = Field(default_factory=list, description="Optional tags")
    exclude_from_budget: bool = Field(
        default=False,
        description="Exclude this transaction from budget calculations",
    )
    exclude_from_ei: bool = Field(
        default=False,
        description="Exclude this transaction from expense/income analytics",
    )
    notes: str | None = Field(
        default=None, max_length=1000, description="Optional notes"
    )
    idempotency_key: str | None = Field(
        default=None,
        min_length=8,
        max_length=255,
        description=(
            "Retry-safe write key. Reusing the key with the same payload returns "
            "the original transaction; a different payload is rejected."
        ),
    )

    @field_validator("tags", mode="before")
    @classmethod
    def validate_tags(cls, v: object) -> list[str]:
        if not isinstance(v, (list, tuple)):
            raise ValueError("tags must be an array of strings")
        if any(not isinstance(tag, str) for tag in v):
            raise ValueError("tags must contain only strings")
        tags = list(v)
        try:
            return normalize_transaction_tags_for_write(tags)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator(
        "currency",
        "original_currency",
        "settled_currency",
        "fx_fee_currency",
    )
    @classmethod
    def validate_currency_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_currency_code(value)


class TransactionParseRequest(BaseModel):
    """Request for AI-powered transaction parsing from natural language."""

    model_config = ConfigDict(strict=True)

    text: Annotated[str, Field(min_length=1, max_length=200)]


class TransactionDefaultsSuggestionRequest(BaseModel):
    """Sensitive manual-entry text sent to the GLM-backed suggestion service."""

    model_config = ConfigDict(strict=False, extra="forbid")

    query: Annotated[str, Field(min_length=1, max_length=500)]
    amount: Decimal | None = Field(default=None, gt=0)
    transaction_type: Literal["expense", "income", "transfer"]


class TransactionParseResponse(BaseModel):
    """Parsed transaction, ready for the create API."""

    model_config = ConfigDict(strict=True)

    type: Literal["expense", "income", "transfer"]
    amount: float
    description: str
    date: str  # YYYY-MM-DD
    source_account_id: str | None = None  # null if cannot resolve
    # Receiving account for transfer; else null
    destination_account_id: str | None = None
    category_id: str | None = None
    category_name: str | None = None
    category_path: str | None = None
    confidence: float = Field(default=1.0, ge=0, le=1)


SuggestionConfidence = Literal["none", "low", "medium", "high"]
SuggestionMatchStrategy = Literal[
    "none",
    "text_similarity",
    "tag_similarity",
    "amount_only_fallback",
    "amount_only",
    "category_profile",
    "glm_rerank",
]
SuggestionCandidateSource = Literal[
    "none",
    "recent_rows",
    "expanded_history",
    "category_profile",
    "glm_canonical",
]


class TransactionDefaultsAccountSuggestion(BaseModel):
    """Canonical account candidate selected from safe ledger choices."""

    model_config = ConfigDict(strict=True, extra="forbid")

    id: str
    name: str
    count: int = Field(ge=0)
    score: float | None = Field(default=None, ge=0, le=1)


class TransactionDefaultsCategorySuggestion(BaseModel):
    """Canonical leaf-category candidate selected from safe ledger choices."""

    model_config = ConfigDict(strict=True, extra="forbid")

    id: str
    name: str
    path: str
    count: int = Field(ge=0)
    score: float | None = Field(default=None, ge=0, le=1)


class TransactionDefaultsRecentMatch(BaseModel):
    """Compact evidence row supporting a deterministic bookkeeping suggestion."""

    model_config = ConfigDict(strict=True, extra="forbid")

    description: str
    amount: str
    currency: str
    date: str
    source_account_id: str | None = None
    source_account: str | None = None
    category_id: str | None = None
    category_path: str | None = None
    score: float | None = Field(default=None, ge=0, le=1)
    matched_terms: list[str] = Field(default_factory=list)


class TransactionDefaultsSuggestionResponse(BaseModel):
    """Validated GLM defaults with deterministic ledger-history fallback."""

    model_config = ConfigDict(strict=True, extra="forbid")

    summary: str
    confidence: SuggestionConfidence
    top_account_confidence: SuggestionConfidence
    top_category_confidence: SuggestionConfidence
    match_count: int = Field(ge=0)
    match_basis: SuggestionMatchStrategy
    top_account: TransactionDefaultsAccountSuggestion | None = None
    top_category: TransactionDefaultsCategorySuggestion | None = None
    top_accounts: list[TransactionDefaultsAccountSuggestion] = Field(
        default_factory=list
    )
    top_categories: list[TransactionDefaultsCategorySuggestion] = Field(
        default_factory=list
    )
    suggested_tags: list[str] = Field(default_factory=list)
    suggested_title: str | None = None
    title_confidence: SuggestionConfidence = "none"
    recent_matches: list[TransactionDefaultsRecentMatch] = Field(default_factory=list)
    description_signal: str
    match_strategy: SuggestionMatchStrategy
    overall_score: float | None = Field(default=None, ge=0, le=1)
    top_account_score: float | None = Field(default=None, ge=0, le=1)
    top_category_score: float | None = Field(default=None, ge=0, le=1)
    matched_terms: list[str] = Field(default_factory=list)
    candidate_source: SuggestionCandidateSource
    tag_confidence: SuggestionConfidence


class TransactionUpdateRequest(BaseModel):
    """Request schema for updating a transaction."""

    # Note: strict=False for request schemas to allow JSON type coercion
    model_config = ConfigDict(strict=False, populate_by_name=True, extra="forbid")

    transaction_type: Annotated[
        Literal["expense", "income", "transfer"] | None,
        Field(alias="type", default=None),
    ]
    amount: Decimal | None = Field(default=None, gt=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    entry_kind: str | None = None
    original_amount: Decimal | None = Field(default=None, gt=0)
    original_currency: str | None = Field(default=None, min_length=3, max_length=3)
    settled_amount: Decimal | None = Field(default=None, gt=0)
    settled_currency: str | None = Field(default=None, min_length=3, max_length=3)
    executed_fx_rate: Decimal | None = Field(default=None, gt=0)
    fx_fee_amount: Decimal | None = Field(default=None, ge=0)
    fx_fee_currency: str | None = Field(default=None, min_length=3, max_length=3)
    fx_rate_source: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    transaction_date: Annotated[
        date_type | None,
        Field(alias="date", default=None),
    ]
    source_account_id: str | None = None
    destination_account_id: str | None = None
    category_id: str | None = None
    tags: list[str] | None = None
    exclude_from_budget: bool | None = None
    exclude_from_ei: bool | None = None

    @field_validator("tags", mode="before")
    @classmethod
    def validate_tags(cls, v: object) -> list[str] | None:
        if v is None:
            return None
        if not isinstance(v, (list, tuple)):
            raise ValueError("tags must be an array of strings")
        if any(not isinstance(tag, str) for tag in v):
            raise ValueError("tags must contain only strings")
        tags = list(v)
        try:
            return normalize_transaction_tags_for_write(tags)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc


# =============================================================================
# Response Schemas
# =============================================================================


class TransactionResponse(BaseModel):
    """Response schema for a single transaction."""

    model_config = ConfigDict(strict=True, populate_by_name=True)

    id: str
    journal_entry_id: str
    transaction_type: Annotated[str, Field(alias="type")]
    amount: float
    currency: str
    amount_base: float = Field(
        ...,
        description=(
            "Absolute flow magnitude in ledger reporting currency "
            "(for consistent E/I aggregates)"
        ),
    )
    reporting_currency: str = Field(
        ...,
        description="Ledger reporting currency used for amount_base.",
    )
    entry_kind: str
    subscription_id: str | None = Field(
        default=None,
        description=(
            "Source subscription id when this row is a posted subscription charge."
        ),
    )
    subscription_name: str | None = None
    subscription_source_url: str | None = None
    subscription_icon_key: str | None = None
    subscription_icon_url: str | None = None
    original_amount: float | None = None
    original_currency: str | None = None
    settled_amount: float | None = None
    settled_currency: str | None = None
    executed_fx_rate: float | None = None
    fx_fee_amount: float | None = None
    fx_fee_currency: str | None = None
    fx_rate_source: str | None = None
    reference_fx_rate: float | None = None
    reference_fx_rate_source: str | None = None
    fx_gain_loss_amount: float | None = None
    fx_gain_loss_currency: str | None = None
    description: str
    transaction_date: Annotated[date_type, Field(alias="date")]
    source_account: str
    source_account_id: str | None = None
    destination_account: str
    destination_account_id: str | None = None
    category: str | None = None
    category_id: str | None = None
    category_name: str | None = None
    category_path: str | None = None
    category_icon_key: str | None = None
    tags: list[str] = Field(default_factory=list)
    exclude_from_budget: bool = False
    exclude_from_ei: bool = False


class TransactionListResponse(BaseModel):
    """Response schema for transaction list."""

    model_config = ConfigDict(strict=True)

    transactions: list[TransactionResponse]
    total: int
    page: int
    limit: int


class TransactionSummaryResponse(BaseModel):
    """Tag/date/category-filtered transaction summary for the journal header."""

    model_config = ConfigDict(strict=True)

    income: float
    expense: float
    balance: float
    entries: int
    currency: str


class TransactionCategoryBreakdownItem(BaseModel):
    """Single category row for expense breakdown."""

    model_config = ConfigDict(strict=True)

    category: str
    category_id: str | None = None
    category_name: str | None = None
    category_path: str | None = None
    category_icon_key: str | None = None
    amount: float
    entries: int


class TransactionCategoryBreakdownResponse(BaseModel):
    """Expense breakdown grouped by category."""

    model_config = ConfigDict(strict=True)

    items: list[TransactionCategoryBreakdownItem]
    total: int
    currency: str


class TransactionCreateResponse(BaseModel):
    """Response schema for transaction creation."""

    model_config = ConfigDict(strict=True)

    success: bool
    transaction: TransactionResponse | None = None
    message: str


class TransactionDeleteResponse(BaseModel):
    """Response schema for transaction deletion."""

    model_config = ConfigDict(strict=True)

    success: bool
    message: str


# =============================================================================
# Account Schemas (for dropdowns)
# =============================================================================


class AccountOption(BaseModel):
    """Account option for dropdown selection."""

    model_config = ConfigDict(strict=True, populate_by_name=True)

    id: str
    name: str
    account_type: Annotated[str, Field(alias="type")]
    currency_code: str
    current_balance: float
    card_network: str = "generic"
    card_last4: str | None = None


class AccountsForTypeResponse(BaseModel):
    """Response with accounts suitable for a transaction type."""

    model_config = ConfigDict(strict=True)

    source_accounts: list[AccountOption]
    destination_accounts: list[AccountOption]


class AllAccountsResponse(BaseModel):
    """Response with all accounts."""

    model_config = ConfigDict(strict=True)

    accounts: list[AccountOption]


# =============================================================================
# Category Schemas
# =============================================================================


class CategoryResponse(BaseModel):
    """Response schema for a category."""

    model_config = ConfigDict(strict=True)

    id: str
    name: str
    notes: str | None = None


class CategoriesListResponse(BaseModel):
    """Response schema for categories list."""

    model_config = ConfigDict(strict=True)

    categories: list[CategoryResponse]


# =============================================================================
# Business Tag Schemas
# =============================================================================


class BusinessTagCountItem(BaseModel):
    """Single business tag with transaction count."""

    model_config = ConfigDict(strict=True)

    tag: str
    count: int


class BusinessTagsResponse(BaseModel):
    """Distinct business tags with transaction counts (system/import tags excluded)."""

    model_config = ConfigDict(strict=True)

    tags: list[BusinessTagCountItem]
    total_transactions_with_business_tag: int
