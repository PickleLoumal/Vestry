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

from vestry.attribution.scope import scope_fingerprint
from vestry.ledger.transaction_query import (
    LedgerTransactionQueryParameters,
    TransactionQuerySelectionParameters,
    TransactionTypeValue,
)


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
            "cursor must be an opaque cursor returned by the query"
        ) from exc
    return LedgerTransactionCursor.model_validate(payload)


class LedgerTransactionQueryScope(TransactionQuerySelectionParameters):
    """Canonical identity of one executed transaction detail query."""

    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str = Field(min_length=1)
    entity_scope: str = Field(pattern=r"^ledger:.+")
    relation: Literal["transaction"]
    timezone: str = Field(min_length=1)
    cursor_offset: int = Field(ge=0)
    relational_predicates: list[dict[str, Any]] = Field(default_factory=list)
    query_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_scope(self):
        if self.entity_scope != f"ledger:{self.ledger_id}":
            raise ValueError("transaction query ledger identity mismatch")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("transaction query timezone is invalid") from exc
        return self


class LedgerTransactionReportingAmount(BaseModel):
    """Canonical transaction-date valuation in the ledger reporting currency."""

    model_config = ConfigDict(strict=True, extra="forbid")

    amount: Decimal = Field(strict=False, allow_inf_nan=False)
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class LedgerTransactionQueryItem(BaseModel):
    """One immutable transaction record returned by the query."""

    model_config = ConfigDict(strict=True, extra="forbid")

    transaction_id: str = Field(min_length=1)
    journal_entry_id: str | None = Field(default=None, min_length=1)
    entry_kind: str | None = Field(default=None, min_length=1)
    transaction_type: TransactionTypeValue
    amount: Decimal = Field(strict=False, allow_inf_nan=False)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    reporting_amount: LedgerTransactionReportingAmount | None = None
    exclude_from_ei: bool
    exclude_from_budget: bool
    transaction_date: date = Field(strict=False)
    description: str
    notes: str | None = None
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
    subscription_id: str | None = Field(
        default=None,
        description=(
            "Persisted subscription link. Null means this booking is unlinked, "
            "not that no subscription contract exists. Names are not identity keys."
        ),
    )
    subscription_name: str | None = Field(
        default=None, description="Display name of the persisted linked subscription."
    )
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
        return self


class LedgerTransactionPeriodTotal(BaseModel):
    """Deterministic aggregate over the rows returned on this query page."""

    model_config = ConfigDict(strict=True, extra="forbid")

    period: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    amount: Decimal = Field(strict=False, allow_inf_nan=False)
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

    transaction_date: date = Field(strict=False)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    amount: Decimal = Field(strict=False, allow_inf_nan=False)
    reporting_amount: LedgerTransactionReportingAmount | None = None
    count: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_total(self) -> LedgerTransactionDateTotal:
        value = Decimal(self.amount)
        if not value.is_finite():
            raise ValueError("transaction date total must be finite")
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
                key = (item.transaction_date.isoformat()[:date_width], item.currency)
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
                (
                    total.transaction_date.isoformat()
                    if isinstance(total, LedgerTransactionDateTotal)
                    else total.period,
                    total.currency,
                ): (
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
    query: LedgerTransactionQueryParameters,
    *,
    ledger_id: str,
    timezone: str,
    cursor_offset: int = 0,
    relational_predicates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Attach execution identity to the already normalized source query."""
    payload = {
        **query.model_dump(mode="json", exclude={"cursor", "include_reporting_amount"}),
        "ledger_id": ledger_id,
        "entity_scope": f"ledger:{ledger_id}",
        "relation": "transaction",
        "timezone": timezone,
        "cursor_offset": cursor_offset,
        "relational_predicates": relational_predicates or [],
    }
    payload["query_fingerprint"] = scope_fingerprint(
        {
            key: value
            for key, value in payload.items()
            if key not in {"cursor_offset", "limit"}
        }
    )
    payload["scope_fingerprint"] = scope_fingerprint(payload)
    return payload


def transaction_query_covers_match_set(payload: Mapping[str, Any]) -> bool:
    """Whether this page, by itself, contains the entire matching frontier."""
    return (
        payload["query_scope"]["cursor_offset"] == 0
        and payload["returned_count"] == payload["matched_count"]
    )


__all__ = [
    "LedgerTransactionCursor",
    "LedgerTransactionMatchFrontier",
    "LedgerTransactionPeriodTotal",
    "LedgerTransactionQueryItem",
    "LedgerTransactionQueryScope",
    "LedgerTransactionsQueryResponse",
    "decode_ledger_transaction_cursor",
    "encode_ledger_transaction_cursor",
    "make_ledger_transaction_query_scope",
    "transaction_query_covers_match_set",
]
