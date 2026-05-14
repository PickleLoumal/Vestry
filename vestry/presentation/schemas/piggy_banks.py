"""
Piggy Bank schemas for virtual savings management.

Defines request/response models for piggy bank CRUD operations.
Piggy banks are virtual allocations of existing account balances
for specific savings goals.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

# =============================================================================
# Request Schemas
# =============================================================================


class PiggyBankCreateRequest(BaseModel):
    """Request schema for creating a piggy bank."""

    model_config = ConfigDict(strict=False, populate_by_name=True)

    name: Annotated[
        str,
        Field(min_length=1, max_length=255, description="Savings goal name"),
    ]
    account_ids: list[str] | None = Field(
        default=None,
        description=(
            "One or more asset account IDs (must share the same currency). "
            "Each account may be linked to at most one savings goal."
        ),
    )
    account_id: str | None = Field(
        default=None,
        description=(
            "Legacy single account id; merged with account_ids when both are sent"
        ),
    )
    target_amount: Decimal | None = Field(
        default=None, ge=0, description="Target amount to save (optional)"
    )
    target_currency: str | None = Field(
        default=None,
        min_length=3,
        max_length=3,
        description="Target currency; must match the funding account currency in v1",
    )
    current_amount: Decimal | None = Field(
        default=None, ge=0, description="Initial amount (default 0)"
    )
    start_date: date_type | None = Field(
        default=None, description="When to start saving (optional)"
    )
    target_date: date_type | None = Field(
        default=None, description="Target date to reach the goal (optional)"
    )
    notes: str | None = Field(
        default=None, max_length=2000, description="Additional notes"
    )
    object_group_title: str | None = Field(
        default=None,
        max_length=255,
        description="Group name for organizing piggy banks",
    )
    include_ledger_balance_by_account_id: dict[str, bool] | None = Field(
        default=None,
        description=(
            "Optional map account_id -> count that account's ledger balance toward "
            "progress. When omitted: single linked account defaults to True, "
            "multiple default to False."
        ),
    )

    @model_validator(mode="after")
    def _normalize_funding_accounts(self) -> Self:
        merged: list[str] = []
        if self.account_id and str(self.account_id).strip():
            merged.append(str(self.account_id).strip())
        if self.account_ids:
            for x in self.account_ids:
                s = str(x).strip()
                if s:
                    merged.append(s)
        seen: set[str] = set()
        out: list[str] = []
        for x in merged:
            if x not in seen:
                seen.add(x)
                out.append(x)
        if not out:
            msg = "Provide at least one funding account (account_ids or account_id)."
            raise ValueError(msg)
        self.account_ids = out
        return self


class PiggyBankUpdateRequest(BaseModel):
    """Request schema for updating a piggy bank."""

    model_config = ConfigDict(strict=False, populate_by_name=True)

    name: str | None = Field(default=None, min_length=1, max_length=255)
    target_amount: Decimal | None = Field(default=None, ge=0)
    target_currency: str | None = Field(default=None, min_length=3, max_length=3)
    current_amount: Decimal | None = Field(default=None, ge=0)
    start_date: date_type | None = None
    target_date: date_type | None = None
    notes: str | None = None
    active: bool | None = None
    object_group_title: str | None = None
    account_ids: list[str] | None = Field(
        default=None,
        description="When set, replaces all linked funding accounts (same currency)",
    )
    include_ledger_balance_by_account_id: dict[str, bool] | None = Field(
        default=None,
        description=(
            "When account_ids is set, per-account balance inclusion for the new set; "
            "when only this field is set, updates flags on existing links."
        ),
    )

    @model_validator(mode="after")
    def _normalize_replace_accounts(self) -> Self:
        if self.account_ids is None:
            return self
        seen: set[str] = set()
        out: list[str] = []
        for raw in self.account_ids:
            x = str(raw).strip()
            if not x or x in seen:
                continue
            seen.add(x)
            out.append(x)
        if not out:
            msg = "account_ids must contain at least one account id when provided."
            raise ValueError(msg)
        self.account_ids = out
        return self


class PiggyBankMoneyRequest(BaseModel):
    """Body for goal deposit/withdraw: always books a ledger transfer."""

    model_config = ConfigDict(strict=False)

    amount: Annotated[
        Decimal,
        Field(gt=0, description="Amount to add/remove (positive)"),
    ]
    from_account_id: Annotated[
        str,
        Field(min_length=1, description="Transfer source asset account id"),
    ]
    to_account_id: Annotated[
        str,
        Field(min_length=1, description="Transfer destination asset account id"),
    ]


# =============================================================================
# Response Schemas
# =============================================================================


class PiggyBankLinkedAccountResponse(BaseModel):
    """One funding account linked to a savings goal."""

    model_config = ConfigDict(strict=True)

    id: str
    name: str
    include_ledger_balance: bool = False


class PiggyBankResponse(BaseModel):
    """Response schema for a single piggy bank."""

    model_config = ConfigDict(strict=True, populate_by_name=True)

    id: str
    name: str
    account_id: str
    account_name: str
    linked_accounts: list[PiggyBankLinkedAccountResponse] = Field(default_factory=list)
    currency_code: str
    target_currency: str | None = None
    current_amount: float
    target_amount: float | None = None
    percentage: float | None = Field(default=None, description="Progress 0-100%")
    left_to_save: float | None = None
    save_per_month: float | None = None
    start_date: date_type | None = None
    target_date: date_type | None = None
    notes: str | None = None
    active: bool = True
    order: int = 0
    object_group_id: str | None = None
    object_group_title: str | None = None


class PiggyBankListResponse(BaseModel):
    """Response schema for piggy bank list."""

    model_config = ConfigDict(strict=True)

    piggy_banks: list[PiggyBankResponse]
    total: int
    reporting_currency: str = "HKD"
    total_current_reporting: float = 0.0
    total_target_reporting: float = 0.0
    percentage_reporting: float | None = None


class PiggyBankCreateResponse(BaseModel):
    """Response schema for piggy bank creation."""

    model_config = ConfigDict(strict=True)

    success: bool
    piggy_bank: PiggyBankResponse | None = None
    message: str


class PiggyBankDeleteResponse(BaseModel):
    """Response schema for piggy bank deletion."""

    model_config = ConfigDict(strict=True)

    success: bool
    message: str


class PiggyBankEventResponse(BaseModel):
    """Response schema for a piggy bank event."""

    model_config = ConfigDict(strict=True)

    id: str
    amount: float
    currency: str
    event_date: Annotated[date_type, Field(alias="date")]
    piggy_bank_id: str
    piggy_bank_name: str
    transaction_journal_id: str | None = None


class PiggyBankEventsResponse(BaseModel):
    """Response schema for piggy bank events list."""

    model_config = ConfigDict(strict=True)

    events: list[PiggyBankEventResponse]
    total: int
