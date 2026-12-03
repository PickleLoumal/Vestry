"""
Transaction schemas for daily bookkeeping.

Defines request/response models for transaction CRUD operations.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.application.services.bookkeeping_defaults_contract import (
    BookkeepingDefaultsResult,
)
from vestry.application.services.transaction_parse_contract import (
    TransactionParseRequest as TransactionParseRequest,
)
from vestry.application.services.transaction_parse_contract import (
    TransactionParseResponse as TransactionParseResponse,
)
from vestry.application.services.transaction_semantics import (
    require_bookkeeping_classification,
)
from vestry.ledger.currencies import normalize_currency_code
from vestry.ledger.tag_query import BudgetTag, normalize_transaction_tags_for_write

# =============================================================================
# Request Schemas
# =============================================================================


class SubscriptionChargeCountsResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    start_date: date_type
    transaction_limit: int = Field(ge=1, le=500)
    counts: dict[str, Annotated[int, Field(ge=0)]]


class BookkeepingActivityDay(BaseModel):
    date: date_type
    count: int = Field(ge=0)


class BookkeepingActivityResponse(BaseModel):
    start_date: date_type
    end_date: date_type
    timezone: str
    days: list[BookkeepingActivityDay]


class TransactionDraftFields(BaseModel):
    """Transaction data before classification or posting."""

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
        description=(
            "Currency of amount. When different from the account currency, the "
            "ledger preserves the original amount and resolves dated FX settlement. "
            "Provide settled_amount for an actual recorded settlement."
        ),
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
        description=(
            "Actual account-currency settlement. Required for transfers between "
            "different account currencies; it is the received destination amount. "
            "For an expense/income, omission uses the dated reference FX rate."
        ),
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
        default=None, description="Income and expenses require a parent or child category to post."
    )
    tags: list[str] = Field(
        default_factory=list, description="An expense requires one budget tag. Additional labels are optional."
    )
    exclude_from_budget: bool = Field(
        default=False,
        description="Exclude this transaction from budget calculations",
    )
    exclude_from_ei: bool = Field(
        default=False,
        description="Exclude this transaction from expense/income analytics",
    )
    notes: str | None = Field(
        default=None,
        description="Full source/user notes, preserved with the journal revision",
    )

    @field_validator("tags", mode="before")
    @classmethod
    def validate_tags(cls, v: object) -> list[str]:
        if not isinstance(v, (list, tuple)):
            raise ValueError("tags must be an array of strings")
        if any(not isinstance(tag, str) for tag in v):
            raise ValueError("tags must contain only strings")
        return normalize_transaction_tags_for_write(v)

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


class TransactionCreateFields(TransactionDraftFields):
    """Complete bookkeeping fields shared by API and VQL submissions."""

    @model_validator(mode="after")
    def classified(self):
        require_bookkeeping_classification(
            self.model_dump(
                by_alias=True, include={"transaction_type", "category_id", "tags", "sources"}
            )
        )
        return self


class TransactionCreateRequest(TransactionCreateFields):
    """Request schema for creating a transaction."""

    entry_kind: str | None = Field(
        default=None,
        description=(
            "Optional journal kind. Omit to derive purchase/income/transfer and "
            "foreign_purchase/fx_exchange from type and currencies."
        ),
    )
    fx_rate_source: str | None = Field(
        default=None,
        max_length=64,
        description="Source used for executed FX settlement",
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


class TransactionDefaultsSuggestionRequest(BaseModel):
    """Sensitive manual-entry text sent to the bookkeeping suggestion service."""

    model_config = ConfigDict(strict=False, extra="forbid")

    query: Annotated[str, Field(min_length=1, max_length=500)]
    amount: Decimal | None = Field(default=None, gt=0)
    transaction_type: Literal["expense", "income", "transfer"]


class TransactionDefaultsSuggestionResponse(BookkeepingDefaultsResult):
    """HTTP projection of the canonical bookkeeping-defaults result."""


class TransactionUpdateRequest(BaseModel):
    """Request schema for updating a transaction."""

    # Note: strict=False for request schemas to allow JSON type coercion
    model_config = ConfigDict(strict=False, populate_by_name=True, extra="forbid")

    expected_journal_entry_id: str | None = Field(
        default=None, min_length=36, max_length=36
    )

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
    notes: str | None = None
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


class TransactionReceipt(BaseModel):
    """Committed transaction facts, independent of reporting-currency valuation."""

    model_config = ConfigDict(strict=True, populate_by_name=True)

    id: str
    journal_entry_id: str
    transaction_type: Annotated[str, Field(alias="type")]
    amount: float
    currency: str
    entry_kind: str
    installment_kind: Literal["charge", "fee", "adjustment"] | None = Field(
        default=None, description="Installment business role from journal provenance."
    )
    installment_payment_number: int | None = None
    installment_payments_total: int | None = None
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
    notes: str | None = None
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


class TransactionResponse(TransactionReceipt):
    """Read model enriched with reporting-currency valuation."""

    account_balance_after: float | None = Field(
        default=None,
        description=(
            "Posted ledger balance after this entry for the requested account; "
            "null when history is unavailable. "
            "Same-day entries follow transaction creation order."
        ),
    )
    account_balance_currency: str | None = Field(
        default=None, description="Native currency of the requested account balance."
    )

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


class TransactionListResponse(BaseModel):
    """Response schema for transaction list."""

    model_config = ConfigDict(strict=True)

    transactions: list[TransactionResponse]
    total: int
    page: int
    limit: int


class TransactionSummaryFlowBucket(BaseModel):
    """Reporting-currency income and expense totals for one trend bucket."""

    model_config = ConfigDict(strict=True)

    period: date_type
    income: float
    expense: float
    entries: int


class TransactionSummaryResponse(BaseModel):
    """Tag/date/category-filtered transaction summary for the journal header."""

    model_config = ConfigDict(strict=True)

    income: float
    expense: float
    balance: float
    entries: int
    currency: str
    flow_buckets: list[TransactionSummaryFlowBucket]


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
    transaction: TransactionReceipt | None = None
    message: str


class TransactionDeleteResponse(BaseModel):
    """Response schema for transaction deletion."""

    model_config = ConfigDict(strict=True)

    success: bool
    message: str


class TransactionRestoreRequest(BaseModel):
    """Identity of the deleted revision to restore, never replacement economics."""

    model_config = ConfigDict(strict=True)

    expected_journal_entry_id: str = Field(min_length=36, max_length=36)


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
    card_network: str = "generic"
    card_last4: str | None = None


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

    tag: BudgetTag = Field(strict=False)
    count: int


class BusinessTagsResponse(BaseModel):
    """Distinct business tags with transaction counts (system/import tags excluded)."""

    model_config = ConfigDict(strict=True)

    tags: list[BusinessTagCountItem]
    total_transactions_with_business_tag: int
