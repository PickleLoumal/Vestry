"""Typed contract for the canonical ledger transaction detail query."""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.application.services.ledger_read_contract import (
    ledger_tool_materialized_output_schema,
    ledger_tool_producer_output_schema,
    validate_ledger_tool_materialized_result,
    validate_ledger_tool_producer_result,
)
from vestry.attribution.scope import canonical_scope_payload, scope_fingerprint

TransactionTypeValue = Literal["expense", "income", "transfer", "investment"]
TransactionTextMatch = Literal["exact", "contains", "fuzzy"]
TransactionSortField = Literal[
    "transaction_date",
    "amount",
    "description",
    "relevance",
]
SortDirection = Literal["asc", "desc"]


class LedgerTransactionQueryArgumentError(ValueError):
    """Actionable validation failure for model-authored query arguments."""

    def __init__(
        self,
        message: str,
        *,
        code: str,
        field: str,
        correction: dict[str, Any],
    ) -> None:
        super().__init__(message)
        self._detail = {
            "code": code,
            "message": message,
            "field": field,
            "correction": correction,
        }

    def to_detail(self) -> dict[str, Any]:
        return dict(self._detail)


class LedgerTransactionCursor(BaseModel):
    """Opaque keyset cursor bound to one query and one source frontier."""

    model_config = ConfigDict(strict=True, extra="forbid")

    version: Literal[1]
    after_transaction_id: str = Field(min_length=1)
    query_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


def encode_ledger_transaction_cursor(
    *,
    after_transaction_id: str,
    query_fingerprint: str,
    source_revision: str,
) -> str:
    payload = LedgerTransactionCursor(
        version=1,
        after_transaction_id=after_transaction_id,
        query_fingerprint=query_fingerprint,
        source_revision=source_revision,
    ).model_dump(mode="json")
    encoded = base64.urlsafe_b64encode(
        json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).decode("ascii")
    return encoded.rstrip("=")


def decode_ledger_transaction_cursor(cursor: str) -> LedgerTransactionCursor:
    normalized = str(cursor or "").strip()
    if not normalized:
        raise ValueError("transaction query cursor is empty")
    try:
        padding = "=" * (-len(normalized) % 4)
        raw = base64.b64decode(
            normalized + padding,
            altchars=b"-_",
            validate=True,
        )
        payload = json.loads(raw.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "cursor must be an opaque cursor returned by this tool"
        ) from exc
    return LedgerTransactionCursor.model_validate(payload)


class LedgerTransactionQueryScope(BaseModel):
    """Canonical identity of one executed transaction detail query."""

    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str = Field(min_length=1)
    entity_scope: str = Field(pattern=r"^ledger:.+")
    tool_name: Literal["ledger_transactions_query"]
    as_of: str
    timezone: str = Field(min_length=1)
    start_date: str | None = None
    end_date: str
    transaction_types: list[TransactionTypeValue] = Field(min_length=1)
    text_query: str | None = None
    text_match: TransactionTextMatch
    account_ids_any: list[str] = Field(default_factory=list)
    category_ids_any: list[str] = Field(default_factory=list)
    tags_any: list[str] = Field(default_factory=list)
    currencies_any: list[str] = Field(default_factory=list)
    currencies_exclude: list[str] = Field(default_factory=list)
    amount_min: str | None = None
    amount_max: str | None = None
    exclude_from_ei: bool | None = None
    exclude_from_budget: bool | None = None
    sort_by: TransactionSortField
    sort_direction: SortDirection
    cursor_offset: int = Field(ge=0)
    limit: int | None = Field(default=None, ge=1)
    query_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_scope(self) -> LedgerTransactionQueryScope:
        if self.entity_scope != f"ledger:{self.ledger_id}":
            raise ValueError("transaction query ledger identity mismatch")
        parsed_as_of = date.fromisoformat(self.as_of)
        parsed_end = date.fromisoformat(self.end_date)
        parsed_start = date.fromisoformat(self.start_date) if self.start_date else None
        if parsed_start is not None and parsed_start > parsed_end:
            raise ValueError("transaction query date window is inverted")
        if parsed_end > parsed_as_of:
            raise ValueError("transaction query end_date exceeds as_of")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("transaction query timezone is invalid") from exc
        if self.sort_by == "relevance" and (
            not self.text_query or self.text_match != "fuzzy"
        ):
            raise ValueError(
                "relevance sorting requires text_query and text_match='fuzzy'"
            )
        if self.text_query is not None and self.text_query != self.text_query.strip():
            raise ValueError("transaction query text_query is not canonical")
        for field_name in (
            "transaction_types",
            "account_ids_any",
            "category_ids_any",
            "tags_any",
            "currencies_any",
            "currencies_exclude",
        ):
            values = getattr(self, field_name)
            if any(not value.strip() for value in values):
                raise ValueError(
                    f"transaction query {field_name} contains an empty value"
                )
            if len({value.casefold() for value in values}) != len(values):
                raise ValueError(f"transaction query {field_name} contains duplicates")
        if any(
            currency != currency.upper()
            or len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
            for currency in (*self.currencies_any, *self.currencies_exclude)
        ):
            raise ValueError("transaction query currencies are not canonical")
        amount_bounds = [
            Decimal(value)
            for value in (self.amount_min, self.amount_max)
            if value is not None
        ]
        if any(not value.is_finite() for value in amount_bounds):
            raise ValueError("transaction query amount bounds must be finite")
        if (
            self.amount_min is not None
            and self.amount_max is not None
            and Decimal(self.amount_min) > Decimal(self.amount_max)
        ):
            raise ValueError("transaction query amount range is inverted")
        if (
            self.amount_min is not None
            or self.amount_max is not None
            or self.sort_by == "amount"
        ) and len(self.currencies_any) != 1:
            raise ValueError(
                "amount filtering or sorting requires exactly one currency"
            )
        expected_query_fingerprint = scope_fingerprint(
            self.model_dump(
                exclude={
                    "cursor_offset",
                    "limit",
                    "query_fingerprint",
                    "scope_fingerprint",
                }
            )
        )
        if self.query_fingerprint != expected_query_fingerprint:
            raise ValueError("transaction query identity fingerprint mismatch")
        expected = scope_fingerprint(self.model_dump(exclude={"scope_fingerprint"}))
        if self.scope_fingerprint != expected:
            raise ValueError("transaction query scope fingerprint mismatch")
        return self


class LedgerTransactionReportingAmount(BaseModel):
    """Canonical transaction-date valuation in the ledger reporting currency."""

    model_config = ConfigDict(strict=True, extra="forbid")

    amount: str
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class LedgerTransactionQueryItem(BaseModel):
    """One immutable transaction record returned by the query."""

    model_config = ConfigDict(strict=True, extra="forbid")

    transaction_id: str = Field(min_length=1)
    journal_entry_id: str | None = Field(default=None, min_length=1)
    entry_kind: str | None = Field(default=None, min_length=1)
    transaction_type: TransactionTypeValue
    amount: str
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    reporting_amount: LedgerTransactionReportingAmount | None = None
    exclude_from_ei: bool
    exclude_from_budget: bool
    transaction_date: str
    description: str
    source_account_id: str | None = None
    source_account: str | None = None
    destination_account_id: str | None = None
    destination_account: str | None = None
    account_id: str
    account_name: str
    card_network: Literal[
        "visa",
        "mastercard",
        "amex",
        "unionpay",
        "jcb",
        "discover",
        "diners",
        "generic",
    ]
    card_last4: str | None = Field(default=None, pattern=r"^[0-9]{4}$")
    category_id: str | None = None
    category: str | None = None
    tags: list[str] = Field(default_factory=list)
    subscription_id: str | None = None
    subscription_name: str | None = None
    installment_kind: Literal["charge", "fee", "adjustment"] | None = None
    installment_plan_id: str | None = None
    installment_source_plan_ids: list[str] = Field(default_factory=list)
    installment_payment_number: int | None = Field(default=None, ge=1)
    installment_payments_total: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_source_record(self) -> LedgerTransactionQueryItem:
        amount = Decimal(self.amount)
        if not amount.is_finite() or (
            self.reporting_amount is not None
            and not Decimal(self.reporting_amount.amount).is_finite()
        ):
            raise ValueError("transaction query item amount must be finite")
        date.fromisoformat(self.transaction_date)
        return self


class LedgerTransactionPeriodTotal(BaseModel):
    """Deterministic aggregate over the rows returned on this query page."""

    model_config = ConfigDict(strict=True, extra="forbid")

    period: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    amount: str
    reporting_amount: LedgerTransactionReportingAmount | None = None
    count: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_total(self) -> LedgerTransactionPeriodTotal:
        value = Decimal(self.amount)
        if not value.is_finite():
            raise ValueError("transaction period total must be finite")
        date.fromisoformat(f"{self.period}-01")
        return self


class LedgerTransactionDateTotal(BaseModel):
    """Deterministic aggregate over returned rows for one calendar date."""

    model_config = ConfigDict(strict=True, extra="forbid")

    transaction_date: str
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    amount: str
    reporting_amount: LedgerTransactionReportingAmount | None = None
    count: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_total(self) -> LedgerTransactionDateTotal:
        value = Decimal(self.amount)
        if not value.is_finite():
            raise ValueError("transaction date total must be finite")
        date.fromisoformat(self.transaction_date)
        return self


class LedgerTransactionMatchFrontier(BaseModel):
    """Complete generation-time identity frontier used to prove match counts."""

    model_config = ConfigDict(strict=True, extra="forbid")

    algorithm: Literal[
        "ledger-transaction-frontier-v1",
        "ledger-transaction-frontier-v2",
    ]
    source_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    record_keys: list[str]
    record_dates: list[str]

    @model_validator(mode="after")
    def validate_frontier(self) -> LedgerTransactionMatchFrontier:
        if any(not key.strip() for key in self.record_keys):
            raise ValueError("transaction match frontier contains an empty record key")
        if len(set(self.record_keys)) != len(self.record_keys):
            raise ValueError(
                "transaction match frontier contains duplicate record keys"
            )
        if len(self.record_dates) != len(self.record_keys):
            raise ValueError("transaction match frontier date alignment mismatch")
        for record_date in self.record_dates:
            date.fromisoformat(record_date)
        return self


class LedgerTransactionQueryAdjustment(BaseModel):
    """One producer-owned adjustment to an unsafe query request."""

    model_config = ConfigDict(strict=True, extra="forbid")

    code: Literal["cross_currency_amount_sort_replaced"]
    requested_sort_by: Literal["amount"]
    effective_sort_by: Literal["transaction_date"]
    reason: str = Field(min_length=1)


class LedgerTransactionsQueryResponse(BaseModel):
    """Validated Chat/tool response for transaction detail search."""

    model_config = ConfigDict(strict=True, extra="forbid")

    availability: Literal["available"]
    summary_text: str = Field(min_length=1)
    query_scope: LedgerTransactionQueryScope
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    match_frontier: LedgerTransactionMatchFrontier
    items: list[LedgerTransactionQueryItem]
    include_items: bool = True
    returned_period_totals: list[LedgerTransactionPeriodTotal]
    returned_date_totals: list[LedgerTransactionDateTotal]
    matched_count: int = Field(ge=0)
    distinct_transaction_dates: list[str]
    distinct_transaction_date_count: int = Field(ge=0)
    returned_count: int = Field(ge=0)
    next_cursor: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    has_more: bool
    query_adjustments: list[LedgerTransactionQueryAdjustment] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def validate_result(self) -> LedgerTransactionsQueryResponse:
        if self.scope_fingerprint != self.query_scope.scope_fingerprint:
            raise ValueError("transaction query result scope mismatch")
        if self.match_frontier.algorithm == "ledger-transaction-frontier-v2" and any(
            item.journal_entry_id is None or item.entry_kind is None
            for item in self.items
        ):
            raise ValueError(
                "transaction frontier v2 items require current journal identity"
            )
        if self.returned_count != len(self.items):
            raise ValueError("transaction query returned_count mismatch")
        for field, date_width, totals in (
            ("period", 7, self.returned_period_totals),
            ("transaction_date", 10, self.returned_date_totals),
        ):
            expected: dict[
                tuple[str, str], tuple[Decimal, Decimal | None, str | None, int]
            ] = {}
            for item in self.items:
                key = (item.transaction_date[:date_width], item.currency)
                reporting_currency = (
                    item.reporting_amount.currency if item.reporting_amount else None
                )
                amount, reporting, currency, count = expected.get(
                    key,
                    (
                        Decimal(0),
                        Decimal(0) if reporting_currency else None,
                        reporting_currency,
                        0,
                    ),
                )
                if currency != reporting_currency:
                    raise ValueError("transaction query mixes reporting currencies")
                expected[key] = (
                    amount + Decimal(item.amount),
                    reporting + Decimal(item.reporting_amount.amount)
                    if item.reporting_amount is not None and reporting is not None
                    else None,
                    currency,
                    count + 1,
                )
            declared = {
                (getattr(total, field), total.currency): (
                    Decimal(total.amount),
                    Decimal(total.reporting_amount.amount)
                    if total.reporting_amount
                    else None,
                    total.reporting_amount.currency if total.reporting_amount else None,
                    total.count,
                )
                for total in totals
            }
            if len(totals) != len(expected) or declared != expected:
                raise ValueError(f"transaction query returned {field} totals mismatch")
        if self.source_revision != self.match_frontier.source_revision:
            raise ValueError("transaction query source revision mismatch")
        if self.matched_count != len(self.match_frontier.record_keys):
            raise ValueError("transaction query matched_count frontier mismatch")
        expected_dates = sorted(set(self.match_frontier.record_dates))
        if self.distinct_transaction_dates != expected_dates:
            raise ValueError("transaction query distinct dates frontier mismatch")
        if self.distinct_transaction_date_count != len(expected_dates):
            raise ValueError("transaction query distinct date count mismatch")
        if self.returned_count > self.matched_count:
            raise ValueError("transaction query returned more rows than matched")
        if (
            self.query_scope.limit is not None
            and self.returned_count > self.query_scope.limit
        ):
            raise ValueError("transaction query returned_count exceeds limit")
        if self.query_scope.cursor_offset > self.matched_count:
            raise ValueError("transaction query cursor exceeds matched rows")
        expected_has_more = (
            self.query_scope.cursor_offset + self.returned_count < self.matched_count
        )
        if self.has_more != expected_has_more:
            raise ValueError("transaction query has_more mismatch")
        if self.has_more != (self.next_cursor is not None):
            raise ValueError("transaction query pagination state mismatch")
        if self.next_cursor is not None:
            cursor = decode_ledger_transaction_cursor(self.next_cursor)
            if (
                not self.items
                or cursor.after_transaction_id != self.items[-1].transaction_id
            ):
                raise ValueError("transaction query next_cursor boundary mismatch")
            if cursor.query_fingerprint != self.query_scope.query_fingerprint:
                raise ValueError("transaction query next_cursor identity mismatch")
            if cursor.source_revision != self.source_revision:
                raise ValueError("transaction query next_cursor revision mismatch")
        return self


def make_ledger_transaction_query_scope(
    *,
    ledger_id: str,
    as_of: date,
    timezone: str,
    start_date: date | None,
    end_date: date,
    transaction_types: list[str],
    text_query: str | None,
    text_match: str,
    account_ids_any: list[str],
    category_ids_any: list[str],
    tags_any: list[str],
    currencies_any: list[str],
    amount_min: Decimal | None,
    amount_max: Decimal | None,
    sort_by: str,
    sort_direction: str,
    cursor_offset: int,
    limit: int | None,
    exclude_from_ei: bool | None = None,
    exclude_from_budget: bool | None = None,
    currencies_exclude: list[str] | None = None,
) -> dict[str, Any]:
    """Build and validate a stable, ledger-bound query scope."""

    payload = canonical_scope_payload(
        {
            "ledger_id": str(ledger_id),
            "entity_scope": f"ledger:{ledger_id}",
            "tool_name": "ledger_transactions_query",
            "as_of": as_of.isoformat(),
            "timezone": timezone,
            "start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat(),
            "transaction_types": sorted(set(transaction_types)),
            "text_query": str(text_query).strip() if text_query else None,
            "text_match": text_match,
            "account_ids_any": sorted(set(account_ids_any)),
            "category_ids_any": sorted(set(category_ids_any)),
            "tags_any": sorted(set(tags_any), key=str.casefold),
            "currencies_any": sorted(set(currencies_any)),
            "currencies_exclude": sorted(set(currencies_exclude or [])),
            "amount_min": str(amount_min) if amount_min is not None else None,
            "amount_max": str(amount_max) if amount_max is not None else None,
            "sort_by": sort_by,
            "sort_direction": sort_direction,
            "cursor_offset": cursor_offset,
            "limit": limit,
            "exclude_from_ei": exclude_from_ei,
            "exclude_from_budget": exclude_from_budget,
        }
    )
    payload["query_fingerprint"] = scope_fingerprint(
        {
            key: value
            for key, value in payload.items()
            if key not in {"cursor_offset", "limit"}
        }
    )
    payload["scope_fingerprint"] = scope_fingerprint(payload)
    return LedgerTransactionQueryScope.model_validate(payload).model_dump(mode="json")


def transaction_query_covers_match_set(payload: Mapping[str, Any]) -> bool:
    """Whether this page, by itself, contains the entire matching frontier."""
    return (
        payload["query_scope"]["cursor_offset"] == 0
        and payload["returned_count"] == payload["matched_count"]
    )


def validate_ledger_transaction_query_result(payload: Any) -> dict[str, Any]:
    """Validate and JSON-normalize a transaction query tool result."""

    return validate_ledger_tool_producer_result(
        model=LedgerTransactionsQueryResponse,
        payload=payload,
    )


def ledger_transaction_query_output_schema() -> dict[str, Any]:
    return ledger_tool_producer_output_schema(
        model=LedgerTransactionsQueryResponse,
    )


def validate_ledger_transaction_query_materialized_result(
    payload: Any,
) -> dict[str, Any]:
    return validate_ledger_tool_materialized_result(
        model=LedgerTransactionsQueryResponse,
        tool_name="ledger_transactions_query",
        payload=payload,
    )


def ledger_transaction_query_materialized_output_schema() -> dict[str, Any]:
    return ledger_tool_materialized_output_schema(
        model=LedgerTransactionsQueryResponse,
        tool_name="ledger_transactions_query",
    )


__all__ = [
    "LedgerTransactionCursor",
    "LedgerTransactionMatchFrontier",
    "LedgerTransactionPeriodTotal",
    "LedgerTransactionQueryArgumentError",
    "LedgerTransactionQueryItem",
    "LedgerTransactionQueryScope",
    "LedgerTransactionsQueryResponse",
    "decode_ledger_transaction_cursor",
    "encode_ledger_transaction_cursor",
    "ledger_transaction_query_materialized_output_schema",
    "ledger_transaction_query_output_schema",
    "make_ledger_transaction_query_scope",
    "transaction_query_covers_match_set",
    "validate_ledger_transaction_query_materialized_result",
    "validate_ledger_transaction_query_result",
]
