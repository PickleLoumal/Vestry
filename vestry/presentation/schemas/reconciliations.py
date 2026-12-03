"""
Schemas for account balance reconciliation API.

Money fields are **decimal strings** on the wire (e.g. "2661.79") so values are not
lossy IEEE floats at the HTTP boundary. Validation follows each currency's ISO 4217
minor units without silently rounding the user's amount.
"""

from __future__ import annotations

from datetime import date as Date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    normalize_currency_code,
    quantize_currency_amount,
    validate_currency_amount_precision,
)


def _normalize_money_string(raw: str) -> str:
    s = raw.strip().replace(",", "").replace(" ", "")
    if not s:
        raise ValueError("amount must not be empty")
    try:
        d = Decimal(s)
    except InvalidOperation as exc:
        raise ValueError("amount must be a valid decimal") from exc
    if not d.is_finite():
        raise ValueError("amount must be a finite decimal")
    # Currency is intentionally unavailable in this field validator. Keep the
    # finite decimal compact here; the model validator below applies the exact
    # cross-field ISO 4217 precision contract without rounding.
    return s


class TargetBalanceReconcileRequest(BaseModel):
    model_config = ConfigDict(strict=True, str_strip_whitespace=True)

    target_balance: str = Field(
        ...,
        description='Target ledger balance as a decimal string (e.g. "2661.79")',
    )
    currency: str = Field(..., min_length=3, max_length=3)
    expected_current_balance: str = Field(
        ...,
        description=(
            "Balance the client saw when starting reconcile; decimal string. "
            "Mismatch with server yields 409 stale_balance."
        ),
    )
    idempotency_key: str = Field(..., min_length=8, max_length=255)
    date: Date = Field(
        default_factory=ledger_business_date,
        description="Ledger date for the reconciliation correction entry",
    )
    notes: str | None = Field(None, max_length=2048)

    @field_validator("target_balance", "expected_current_balance")
    @classmethod
    def _validate_money_fields(cls, v: str) -> str:
        return _normalize_money_string(v)

    @field_validator("date", mode="before")
    @classmethod
    def _parse_iso_date_from_json(cls, value: object) -> object:
        # FastAPI decodes JSON before Pydantic validation. Under strict mode,
        # the resulting Python string is not coerced to ``date`` even though
        # the same wire value works through ``model_validate_json``.
        if isinstance(value, str):
            try:
                return Date.fromisoformat(value)
            except ValueError:
                return value
        return value

    @model_validator(mode="after")
    def _validate_currency_minor_units(self) -> TargetBalanceReconcileRequest:
        currency = normalize_currency_code(self.currency)
        self.currency = currency
        for field_name in ("target_balance", "expected_current_balance"):
            amount = Decimal(getattr(self, field_name))
            validate_currency_amount_precision(amount, currency)
            setattr(
                self,
                field_name,
                format(quantize_currency_amount(amount, currency), "f"),
            )
        return self


class ReconciliationRecordResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: str
    account_id: str
    currency: str
    balance_before: Decimal
    target_balance: Decimal
    difference_amount: Decimal
    balance_after: Decimal
    correction_transaction_id: str | None = None
    status: str
    notes: str | None = None
    trigger_source: str
    created_at: str

    @field_serializer(
        "balance_before", "target_balance", "difference_amount", "balance_after"
    )
    def serialize_amount(self, value: Decimal) -> str:
        return format(quantize_currency_amount(value, self.currency), "f")


class TargetBalanceReconcileResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    reconciliation: ReconciliationRecordResponse
    idempotent_retry: bool = False


class TargetBalancePreviewRequest(BaseModel):
    target_balance: str
    as_of: Date | None = None


class TargetBalancePreviewResponse(BaseModel):
    amount: str
    direction: Literal["increase", "decrease"]
    current_balance: str
