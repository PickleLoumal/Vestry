"""Canonical, decimal-preserving reconciliation records."""

from decimal import Decimal
from typing import Annotated, TypedDict

from pydantic import Field

from vestry.temporal_types import BusinessDate, Timestamp

Identity = Annotated[str, Field(json_schema_extra={"format": "uuid"})]


class ReconciliationRecord(TypedDict):
    id: Identity
    account_id: Identity
    currency: str
    balance_before: Decimal
    target_balance: Decimal
    difference_amount: Decimal
    balance_after: Decimal
    correction_transaction_id: Identity | None
    status: str
    notes: str | None
    trigger_source: str
    request_kind: str
    transaction_date: BusinessDate
    created_at: Timestamp
