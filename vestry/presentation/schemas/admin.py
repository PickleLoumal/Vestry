"""
Schemas for admin API endpoints.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ReconcileOpeningResponse(BaseModel):
    """Response for opening-balance reconciliation."""

    model_config = ConfigDict(strict=False)

    updated: list[dict]
    errors: list[str]


class ImportCookieResponse(BaseModel):
    """Response for Cookie CSV import."""

    model_config = ConfigDict(strict=False)

    path: str | None = None
    rows_total: int | None = None
    transactions_created: int | None = None
    skipped: int | None = None
    ledgers: int | None = None
    accounts: int | None = None
    errors: list[str] = Field(default_factory=list)
    error: str | None = None


class ResetLedgerResponse(BaseModel):
    """Response for destructive reset command."""

    model_config = ConfigDict(strict=False)

    dry_run: bool
    rows_total: int
    month_counts: dict[str, int]
    normal_transactions: int
    transfer_transactions: int
    total_insert_rows: int
    categories_count: int
    source_ledger_tags: list[str]
    opening_balances: dict
    deleted_counts: dict[str, int] | None = None
    ledger_created: str | None = None
    accounts_created: int | None = None
    categories_created: int | None = None
    transactions_inserted: int | None = None
    transactions_skipped: int | None = None


class DiagMonthResponse(BaseModel):
    """Response for diagnostic month summary."""

    model_config = ConfigDict(strict=False)

    year: int
    month: int
    window: dict
    per_type: list[dict]
    net: float
    per_ledger: list[dict]
    per_currency: list[dict]
    quant_ssot: dict

