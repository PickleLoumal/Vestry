"""Source-owned transaction query request and deterministic frontier selection."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from vestry.domain.entities.transaction import Transaction
from vestry.ledger.tag_query import (
    normalize_tags_for_api,
    normalize_transaction_tags_for_write,
    row_matches_business_tag_filter,
)
from vestry.vql.text_match import TextFeatures, normalize_literal, text_similarity

TransactionTextMatch = Literal["exact", "contains", "fuzzy"]
TransactionSortField = Literal[
    "transaction_date",
    "amount",
    "description",
    "relevance",
]
SortDirection = Literal["asc", "desc"]
TRANSACTION_FRONTIER_ALGORITHM = "ledger-transaction-frontier-v2"


TransactionTypeValue = Literal["expense", "income", "transfer", "investment"]
CurrencyCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{3}$"),
]


def normalized_query_values(values: list[str] | None) -> list[str]:
    """Canonical set-valued query inputs, preserving first display spelling."""
    normalized: dict[str, str] = {}
    for value in values or []:
        value = value.strip()
        if value:
            normalized.setdefault(value.casefold(), value)
    return sorted(normalized.values(), key=str.casefold)


class TransactionQuerySelectionParameters(BaseModel):
    """Source-owned query semantics shared by planning and persisted scope."""

    model_config = ConfigDict(extra="forbid")

    as_of: date = Field(
        strict=False,
        description=(
            "Inclusive ledger-local observation date; defaults to the fixed "
            "business date of this run."
        ),
    )
    start_date: date | None = Field(default=None, strict=False)
    end_date: date | None = Field(default=None, strict=False)
    transaction_types: list[TransactionTypeValue] = Field(
        default_factory=lambda: ["expense", "income", "investment", "transfer"]
    )
    entry_kinds_any: list[str] = Field(
        default_factory=list,
        description=(
            "Posted journal kinds, e.g. subscription_charge or installment_charge; "
            "independent of expense category."
        ),
    )
    text_query: str | None = None
    text_match: TransactionTextMatch = "contains"
    account_ids_any: list[str] = Field(default_factory=list)
    category_ids_any: list[str] = Field(default_factory=list)
    tags_any: list[str] = Field(default_factory=list)
    currencies_any: list[CurrencyCode] = Field(
        default_factory=list,
        description=(
            "Exactly one currency is required for native amount filtering or "
            "sorting. Cross-currency amounts have no common ordering without "
            "conversion."
        ),
    )
    currencies_exclude: list[CurrencyCode] = Field(default_factory=list)
    amount_min: Decimal | None = Field(default=None, strict=False, allow_inf_nan=False)
    amount_max: Decimal | None = Field(default=None, strict=False, allow_inf_nan=False)
    sort_by: TransactionSortField = "transaction_date"
    sort_direction: SortDirection = "desc"
    limit: int | None = Field(
        default=None,
        gt=0,
        description="Omit for the full relation; no implicit row cap.",
    )
    exclude_from_ei: bool | None = None
    exclude_from_budget: bool | None = None

    @field_validator("transaction_types")
    @classmethod
    def normalize_types(cls, value):
        return normalized_query_values(value) or [
            "expense",
            "income",
            "investment",
            "transfer",
        ]

    @field_validator("entry_kinds_any", "account_ids_any", "category_ids_any")
    @classmethod
    def normalize_ids(cls, value):
        return normalized_query_values(value)

    @field_validator("tags_any")
    @classmethod
    def normalize_tags(cls, value):
        return normalize_transaction_tags_for_write(normalized_query_values(value))

    @field_validator("currencies_any", "currencies_exclude")
    @classmethod
    def normalize_currencies(cls, value):
        return normalized_query_values(value)

    @field_validator("text_query")
    @classmethod
    def normalize_text(cls, value):
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def resolve_selection(self):
        self.end_date = self.end_date or self.as_of
        if self.end_date > self.as_of:
            raise ValueError("end_date must not be after as_of")
        if self.start_date is not None and self.start_date > self.end_date:
            raise ValueError("end_date must be on or after start_date")
        if (
            self.amount_min is not None
            and self.amount_max is not None
            and self.amount_min > self.amount_max
        ):
            raise ValueError("amount_max must be on or after amount_min")
        if (
            self.amount_min is not None
            or self.amount_max is not None
            or self.sort_by == "amount"
        ) and len(self.currencies_any) != 1:
            raise PydanticCustomError(
                "single_currency_required_for_amount_semantics",
                "amount filtering or sorting requires exactly one currency",
            )
        if self.sort_by == "relevance" and (
            self.text_query is None or self.text_match != "fuzzy"
        ):
            raise ValueError(
                "sort_by='relevance' requires text_match='fuzzy' and text_query"
            )
        return self


class LedgerTransactionQueryParameters(TransactionQuerySelectionParameters):
    cursor: str | None = None
    include_reporting_amount: bool = False


@dataclass(frozen=True, slots=True)
class LedgerTransactionQueryRequest:
    start_date: date | None
    end_date: date
    transaction_types: tuple[str, ...]
    text_query: str | None
    text_match: TransactionTextMatch
    account_ids_any: tuple[str, ...]
    category_ids_any: tuple[str, ...]
    tags_any: tuple[str, ...]
    currencies_any: tuple[str, ...]
    amount_min: Decimal | None
    amount_max: Decimal | None
    sort_by: TransactionSortField
    sort_direction: SortDirection
    after_transaction_id: str | None
    expected_source_revision: str | None
    limit: int | None
    exclude_from_ei: bool | None = None
    exclude_from_budget: bool | None = None
    currencies_exclude: tuple[str, ...] = ()
    include_reporting_amount: bool = False
    entry_kinds_any: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class LedgerTransactionQuerySelection:
    record_keys: tuple[str, ...]
    record_dates: tuple[str, ...]
    selected_record_keys: tuple[str, ...]
    source_revision: str
    start_index: int
    next_record_id: str | None


@dataclass(frozen=True, slots=True)
class LedgerTransactionAccountIdentity:
    id: str
    name: str
    card_network: str
    card_last4: str | None


@dataclass(frozen=True, slots=True)
class LedgerTransactionQueryPage:
    ledger_id: str
    rows: tuple[Transaction, ...]
    reporting_currency: str | None
    reporting_amounts: tuple[Decimal, ...]
    record_keys: tuple[str, ...]
    record_dates: tuple[str, ...]
    source_revision: str
    start_index: int
    next_record_id: str | None
    account_identities: tuple[LedgerTransactionAccountIdentity, ...] = ()


def _matches_request(
    tx: Transaction,
    request: LedgerTransactionQueryRequest,
    fuzzy_query: TextFeatures | None,
) -> tuple[bool, float]:
    if (
        request.exclude_from_ei is not None
        and tx.exclude_from_ei != request.exclude_from_ei
    ):
        return False, 0.0
    if (
        request.exclude_from_budget is not None
        and tx.exclude_from_budget != request.exclude_from_budget
    ):
        return False, 0.0
    if request.start_date is not None and tx.date < request.start_date:
        return False, 0.0
    if tx.date > request.end_date:
        return False, 0.0
    if tx.transaction_type.value not in request.transaction_types:
        return False, 0.0
    if request.entry_kinds_any and tx.entry_kind not in request.entry_kinds_any:
        return False, 0.0
    if request.account_ids_any and not {
        str(tx.source_account_id or ""),
        str(tx.destination_account_id or ""),
    }.intersection(request.account_ids_any):
        return False, 0.0
    if request.category_ids_any and str(tx.category_id or "") not in {
        str(value) for value in request.category_ids_any
    }:
        return False, 0.0
    if request.tags_any and not any(
        row_matches_business_tag_filter(tx.tags, tag) for tag in request.tags_any
    ):
        return False, 0.0
    if request.currencies_any and tx.currency.upper() not in request.currencies_any:
        return False, 0.0
    if tx.currency.upper() in request.currencies_exclude:
        return False, 0.0
    if request.amount_min is not None and tx.amount < request.amount_min:
        return False, 0.0
    if request.amount_max is not None and tx.amount > request.amount_max:
        return False, 0.0
    if request.text_query is None:
        return True, 0.0
    if fuzzy_query is not None:
        match = text_similarity(fuzzy_query, TextFeatures.from_text(tx.description))
        return match.is_match, match.score
    query = normalize_literal(request.text_query)
    description = normalize_literal(tx.description)
    if request.text_match == "exact":
        return description == query, 0.0
    return query in description, 0.0


def _sort_value(
    tx: Transaction,
    *,
    request: LedgerTransactionQueryRequest,
    relevance: dict[str, float],
) -> object:
    if request.sort_by == "amount":
        return tx.amount
    if request.sort_by == "description":
        return normalize_literal(tx.description)
    if request.sort_by == "relevance":
        return relevance[tx.id]
    return tx.date


def _transaction_source_record(tx: Transaction) -> dict[str, Any]:
    return {
        "transaction_id": tx.id,
        "journal_entry_id": tx.journal_entry_id,
        "entry_kind": tx.entry_kind,
        "installment_kind": tx.installment_kind,
        "installment_plan_id": tx.installment_plan_id,
        "installment_source_plan_ids": tx.installment_source_plan_ids,
        "installment_payment_number": tx.installment_payment_number,
        "installment_payments_total": tx.installment_payments_total,
        "exclude_from_ei": tx.exclude_from_ei,
        "exclude_from_budget": tx.exclude_from_budget,
        "transaction_type": tx.transaction_type.value,
        "amount": format(tx.amount, "f"),
        "currency": tx.currency.upper(),
        "transaction_date": tx.date.isoformat(),
        "description": tx.description,
        "notes": tx.notes,
        "source_account_id": tx.source_account_id,
        "destination_account_id": tx.destination_account_id,
        "category_id": tx.category_id,
        "tags": normalize_tags_for_api(tx.tags),
    }


def transaction_source_revision(rows: Sequence[Transaction]) -> str:
    """Hash one canonical transaction frontier for reads, tools, and replay."""

    canonical = {
        "algorithm": TRANSACTION_FRONTIER_ALGORITHM,
        "records": [_transaction_source_record(tx) for tx in rows],
    }
    encoded = json.dumps(
        canonical,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def select_transaction_query_page(
    rows: list[Transaction],
    request: LedgerTransactionQueryRequest,
) -> LedgerTransactionQuerySelection:
    relevance: dict[str, float] = {}
    matched: list[Transaction] = []
    fuzzy_query = (
        TextFeatures.from_text(request.text_query)
        if request.text_query and request.text_match == "fuzzy"
        else None
    )
    for tx in rows:
        is_match, score = _matches_request(tx, request, fuzzy_query)
        if not is_match:
            continue
        matched.append(tx)
        relevance[tx.id] = score
    matched.sort(
        key=lambda tx: (
            _sort_value(tx, request=request, relevance=relevance),
            tx.date,
            tx.id,
        ),
        reverse=request.sort_direction == "desc",
    )
    revision = transaction_source_revision(matched)
    if (
        request.expected_source_revision is not None
        and request.expected_source_revision != revision
    ):
        raise ValueError(
            "transaction query source snapshot changed; restart pagination"
        )
    record_keys = tuple(tx.id for tx in matched)
    record_dates = tuple(tx.date.isoformat() for tx in matched)
    start_index = 0
    if request.after_transaction_id is not None:
        try:
            start_index = record_keys.index(request.after_transaction_id) + 1
        except ValueError as exc:
            raise ValueError(
                "transaction query cursor boundary is missing; restart pagination"
            ) from exc
    end_index = None if request.limit is None else start_index + request.limit
    selected = record_keys[start_index:end_index]
    next_record_id = (
        selected[-1] if start_index + len(selected) < len(record_keys) else None
    )
    return LedgerTransactionQuerySelection(
        record_keys=record_keys,
        record_dates=record_dates,
        selected_record_keys=selected,
        source_revision=revision,
        start_index=start_index,
        next_record_id=next_record_id,
    )


__all__ = [
    "TRANSACTION_FRONTIER_ALGORITHM",
    "LedgerTransactionQueryPage",
    "LedgerTransactionQueryRequest",
    "LedgerTransactionQuerySelection",
    "select_transaction_query_page",
    "transaction_source_revision",
]
