"""
Schemas for account balance reconciliation API.

Money fields are **decimal strings** on the wire (e.g. "2661.79") so values are not
lossy IEEE floats at the HTTP boundary. Validation normalizes to two fractional digits.
"""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field, field_validator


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
    try:
        d = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    except InvalidOperation as exc:
        raise ValueError("amount must be a valid decimal") from exc
    return format(d, "f")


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
            'Balance the client saw when starting reconcile; decimal string. '
            "Mismatch with server yields 409 stale_balance."
        ),
    )
    idempotency_key: str = Field(..., min_length=8, max_length=255)
    notes: str | None = Field(None, max_length=2048)

    @field_validator("target_balance", "expected_current_balance")
    @classmethod
    def _validate_money_fields(cls, v: str) -> str:
        return _normalize_money_string(v)


class ReconciliationRecordResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: str
    account_id: str
    currency: str
    balance_before: float
    target_balance: float
    difference_amount: float
    balance_after: float
    correction_transaction_id: str | None = None
    status: str
    notes: str | None = None
    trigger_source: str
    created_at: str


class TargetBalanceReconcileResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    reconciliation: ReconciliationRecordResponse
    idempotent_retry: bool = False
