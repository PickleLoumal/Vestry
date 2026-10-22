"""
Account management schemas.

Request/Response models for ledger account operations.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from vestry.ledger.account_classification import DebtClass, LiquidityClass
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    normalize_currency_code,
    validate_currency_amount_precision,
)

CardNetwork = Literal["generic", "visa", "mastercard", "amex", "unionpay", "jcb"]
AccountType = Literal["asset", "liability", "credit_card"]
PaymentMode = Literal["minimum", "full", "custom"]
TimelineSegmentState = Literal["pending", "active", "inactive"]
PaymentProgressKind = Literal["paid", "overpaid"]
CreditCardCycleState = Literal["open", "naturally_closed"]
CreditCardObligationState = Literal["forecast", "unpaid", "partially_paid", "paid"]
CreditCardReminderDisposition = Literal["active", "user_suppressed"]
CreditCardReminderState = Literal[
    "not_eligible",
    "upcoming",
    "overdue",
    "suppressed",
    "resolved",
]


def normalize_card_last4(value: str | None) -> str | None:
    if value is None:
        return None
    candidate = value.strip()
    if candidate == "":
        return None
    if re.fullmatch(r"\d{4}", candidate) is None:
        raise ValueError("card_last4 must contain exactly 4 digits")
    return candidate


class CreditCardProfileInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    issuer: str | None = Field(None, max_length=255)
    credit_limit: Decimal | None = Field(None, ge=0, allow_inf_nan=False, strict=False)
    closing_date: date | None = Field(
        None,
        strict=False,
        description=(
            "Statement closing date for the selected cycle; "
            "future cycles repeat monthly from this date."
        ),
    )
    due_date: date | None = Field(
        None,
        strict=False,
        description=(
            "Payment due date for the selected cycle; "
            "future cycles preserve its calendar-month offset."
        ),
    )
    default_funding_account_id: str | None = Field(None)
    repayment_behavior: Literal["full", "minimum", "custom"] | None = None
    apr: float | None = Field(None, ge=0, le=100)
    planned_monthly_payment: Decimal | None = Field(
        None, gt=0, allow_inf_nan=False, strict=False
    )

    @model_validator(mode="after")
    def validate_cycle_dates(self):
        dates = (self.closing_date, self.due_date)
        if any(d is not None for d in dates):
            if not all(d is not None for d in dates):
                missing = [
                    {"type": "missing", "loc": (field,), "input": None}
                    for field in ("closing_date", "due_date")
                    if getattr(self, field) is None
                ]
                raise ValidationError.from_exception_data(type(self).__name__, missing)
            if not self.closing_date < self.due_date:
                raise ValueError("Payment due date must follow the statement date")
        return self


class CreditCardCycleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    closing_date: date
    due_date: date
    expected_closing_date: date
    expected_due_date: date


class CreditCardProfileResponse(CreditCardProfileInput):
    model_config = ConfigDict(strict=True, extra="ignore")

    # Read-only legacy import metadata; editing uses concrete statement dates.
    statement_day: int | None = Field(
        None, ge=1, le=31, json_schema_extra={"readOnly": True}
    )
    payment_due_day: int | None = Field(
        None, ge=1, le=31, json_schema_extra={"readOnly": True}
    )
    cycle_start_date: date | None = Field(None, strict=False)
    current_statement_date: str | None = None
    current_payment_due_date: str | None = None
    next_statement_due_date: str | None = None
    credit_limit: float | None = Field(None, ge=0, allow_inf_nan=False)
    planned_monthly_payment: float | None = Field(None, gt=0, allow_inf_nan=False)
    installment_outstanding_amount: float | None = Field(
        None,
        allow_inf_nan=False,
        description=(
            "Remaining installment commitments not yet posted into the ledger balance"
        ),
    )
    total_exposure_amount: float | None = Field(
        None,
        allow_inf_nan=False,
        description=(
            "Combined card exposure = current owed + unposted installment commitments"
        ),
    )
    available_credit: float | None = Field(
        None,
        allow_inf_nan=False,
        description=(
            "Remaining available credit after current balance and installment "
            "commitments"
        ),
    )
    utilization_pct: float | None = Field(
        None,
        allow_inf_nan=False,
        description="Credit utilization percentage including installment commitments",
    )
    next_statement_amount: float | None = Field(
        None,
        allow_inf_nan=False,
        description="Backend-calculated open-cycle statement amount as of today",
    )
    next_statement_new_charges: float | None = Field(
        None,
        allow_inf_nan=False,
        description=(
            "Open-cycle net new charges (excludes carryover from prior cycles)"
        ),
    )
    next_statement_cycle_start: str | None = Field(
        None,
        description="Inclusive start date for the open statement cycle",
    )
    next_statement_previous_balance: float | None = Field(None, allow_inf_nan=False)
    next_statement_payments_credits: float | None = Field(None, allow_inf_nan=False)
    next_statement_balance: float | None = Field(None, allow_inf_nan=False)
    next_statement_paid_amount: float | None = Field(None, allow_inf_nan=False)
    next_statement_excluded_carry_amount: float | None = Field(
        None, allow_inf_nan=False
    )
    next_statement_balance_correction_amount: float | None = Field(
        None, allow_inf_nan=False
    )
    next_statement_cycle_end: str | None = Field(
        None,
        description="Statement closing date for the open cycle",
    )


class CreditCardSeedStatementInput(BaseModel):
    model_config = ConfigDict(strict=False)

    statement_balance: Decimal = Field(..., allow_inf_nan=False, strict=False)
    closing_date: date
    due_date: date
    minimum_due: Decimal = Field(..., ge=0, allow_inf_nan=False, strict=False)

    @model_validator(mode="after")
    def validate_statement_dates_and_amounts(self) -> CreditCardSeedStatementInput:
        if self.due_date <= self.closing_date:
            raise ValueError("due_date must be after closing_date")
        if self.minimum_due > max(self.statement_balance, Decimal(0)):
            raise ValueError("minimum_due cannot exceed statement_balance")
        return self


class CreditCardCycleSpendingProgress(BaseModel):
    """Cycle charges and current-rate projection, separate from payment obligations."""

    as_of_date: str
    period_day_count: int
    observed_day_count: int
    credit_limit: float | None
    daily_spend: list[float] | None
    cumulative_spend: list[float] | None
    daily_payments: list[float] | None
    cumulative_payments: list[float] | None
    daily_statement_balances: list[float | None] | None = Field(
        description=(
            "Canonical end-of-day statement balances through closing or today; "
            "null before ledger coverage."
        ),
    )
    projected_cumulative_spend: list[float]
    projected_due_date_amount: float | None
    closing_day: int
    daily_average_amount: float | None
    exhaustion_day: float | None
    exhaustion_date: str | None


class CreditCardStatementResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    id: str | None = None
    account_id: str
    ledger_id: str
    cycle_start_date: date
    closing_date: date
    due_date: date
    previous_balance: float
    confirmed_balance: float | None = None
    new_charges: float
    new_charges_display: float
    payments_credits: float
    statement_balance: float
    minimum_payment_due: float
    paid_amount: float = Field(
        description="Post-closing settlement, capped at the positive statement balance."
    )
    minimum_remaining_due: float
    full_payment_available: bool
    minimum_payment_available: bool
    later_applied_amount: float
    previous_balance_display: float
    closing_balance_display: float
    closing_balance_kind: Literal["owing", "overpaid", "settled"]
    spending_progress: CreditCardCycleSpendingProgress | None = None
    activity_amounts: dict[str, float]
    credit_activity_total: float
    correction_activity_total: float
    charge_transaction_ids: list[str] = Field(default_factory=list)
    credit_transaction_ids: list[str] = Field(default_factory=list)
    correction_transaction_ids: list[str] = Field(default_factory=list)
    cash_paid_amount: float = Field(
        description="Cash after closing, excluding in-cycle payments and refunds."
    )
    cycle_cash_payments: float = Field(
        description="Cash already included in this cycle balance; not subtracted again."
    )
    balance_basis_adjustment: float
    ledger_difference: float | None = Field(
        description=(
            "Latest bank-confirmed balance minus ledger balance "
            "at that closing date; null when ledger history is unavailable."
        )
    )
    planned_payment_amount: float
    statement_credit_amount: float
    balance_correction_amount: float
    remaining_due: float
    payment_progress_label: str
    payment_progress_kind: PaymentProgressKind
    payment_progress_paid_percent: int = Field(..., ge=0, le=100)
    payment_progress_overpaid_percent: int | None = Field(None, ge=0)
    status: str
    timeline_node_state: TimelineSegmentState | None = None
    timeline_segment_state: TimelineSegmentState | None = None
    source: str
    is_confirmed: bool
    is_open: bool
    carry_forward_disabled: bool = False
    carry_forward_note: str | None = None
    carry_forward_updated_at: str | None = None
    excluded_carry_amount: float = Field(
        0, description="Signed prior carry excluded from this derived closing snapshot."
    )
    excluded_carry_settlement_amount: float = Field(
        0,
        description="In-cycle credits applied to excluded old carry, not to this bill.",
    )
    manually_closed: bool = False
    manual_close_date: date | None = None
    manual_close_note: str | None = None
    manual_close_updated_at: str | None = None
    manual_close_actionable: bool = False
    cycle_state: CreditCardCycleState
    obligation_state: CreditCardObligationState
    payment_attribution_basis: Literal["posting_date"]
    reminder_disposition: CreditCardReminderDisposition = "active"
    reminder_suppression_reason: str | None = None
    reminder_disposition_updated_at: str | None = None
    reminder_suppressed_by_actor: str | None = None
    reminder_state: CreditCardReminderState
    reminder_reason: str
    recommendation_allowed: bool
    notes: str | None = None


class CreditCardStatementCarryForwardRequest(BaseModel):
    model_config = ConfigDict(strict=False)
    disabled: bool
    note: str | None = Field(None, max_length=1000)


class CreditCardStatementManualCloseRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    closed: bool
    close_date: date | None = None
    note: str | None = Field(None, max_length=1000)


class CreditCardStatementPaymentPreviewRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    mode: PaymentMode
    custom_amount: Decimal | None = Field(None, ge=0, allow_inf_nan=False, strict=False)
    funding_account_id: str
    funding_amount: Decimal | None = Field(
        None,
        gt=0,
        allow_inf_nan=False,
        strict=False,
        description="Amount debited from the funding account in its own currency",
    )

    @model_validator(mode="after")
    def validate_custom_amount(self) -> CreditCardStatementPaymentRequest:
        if self.mode == "custom" and self.custom_amount is None:
            raise ValueError("custom_amount is required when mode='custom'")
        return self


class CreditCardStatementPaymentRequest(CreditCardStatementPaymentPreviewRequest):
    payment_date: date | None = None
    idempotency_key: str = Field(..., min_length=8, max_length=255)
    expected_snapshot_fingerprint: str | None = None
    approved_payment_amount: Decimal | None = Field(None, gt=0, allow_inf_nan=False)


class CreditCardStatementPaymentPreviewResponse(BaseModel):
    payment_amount: str
    funding_amount: str
    remaining_due: str
    card_credit: str
    snapshot_fingerprint: str


class CreditCardStatementPaymentResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    statement: CreditCardStatementResponse
    transaction: dict


class AccountUpdateRequest(BaseModel):
    """Request schema for updating an account."""

    model_config = ConfigDict(strict=True)

    name: str | None = Field(None, description="New account name")
    currency_code: str | None = Field(
        None, description="Currency code (e.g., HKD, USD)"
    )
    account_type: AccountType | None = Field(
        None,
        description="Primary account type (asset, liability, or credit_card)",
    )
    liquidity_class: LiquidityClass | None = None
    debt_class: DebtClass | None = None
    opening_balance: Decimal | None = Field(
        default=None,
        allow_inf_nan=False,
        strict=False,
        description="Replacement opening balance in the account currency",
    )
    opening_balance_as_of: date | None = Field(default=None)
    display_order: int | None = Field(default=None, ge=0)
    include_net_worth: bool | None = Field(
        None, description="Whether to include this account in net worth calculation"
    )
    notes: str | None = Field(None, description="Account notes")
    card_network: CardNetwork | None = Field(
        None,
        description=(
            "Payment card brand for UI (visa, mastercard, amex, unionpay, jcb, generic)"
        ),
    )
    card_last4: str | None = Field(
        None,
        description="Safe display-only last four digits of the payment card",
    )
    credit_card: CreditCardProfileInput | None = Field(
        None,
        description="Credit-card specific profile metadata",
    )

    @field_validator("currency_code")
    @classmethod
    def validate_currency_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_currency_code(value)

    @field_validator("card_last4")
    @classmethod
    def validate_card_last4(cls, value: str | None) -> str | None:
        return normalize_card_last4(value)

    @model_validator(mode="after")
    def validate_opening_balance_precision(self) -> AccountUpdateRequest:
        if self.opening_balance is not None and self.currency_code is not None:
            validate_currency_amount_precision(
                self.opening_balance,
                self.currency_code,
            )
        if (
            self.opening_balance_as_of is not None
            and self.opening_balance_as_of > ledger_business_date()
        ):
            raise ValueError("opening_balance_as_of cannot be in the future")
        return self


class AccountCreateRequest(BaseModel):
    """Request schema for creating an account."""

    model_config = ConfigDict(strict=False)

    name: str = Field(..., min_length=1, max_length=255)
    account_type: AccountType = Field(default="asset", description="Account type")
    liquidity_class: LiquidityClass | None = None
    debt_class: DebtClass | None = None
    currency_code: str = Field(..., min_length=3, max_length=3)
    opening_balance: Decimal = Field(
        default=Decimal("0"),
        allow_inf_nan=False,
        strict=False,
    )
    opening_balance_as_of: date | None = Field(default=None)
    include_net_worth: bool = Field(default=True)
    notes: str | None = Field(default=None)
    display_order: int = Field(default=0, ge=0)
    card_network: CardNetwork = Field(
        default="generic",
        description=(
            "Payment card brand for UI (visa, mastercard, amex, unionpay, jcb, generic)"
        ),
    )
    card_last4: str | None = Field(
        default=None,
        description="Safe display-only last four digits of the payment card",
    )
    credit_card: CreditCardProfileInput | None = Field(
        default=None,
        description=(
            "Required for credit_card accounts; provide closing_date "
            "and due_date as concrete dates."
        ),
    )
    seed_statement: CreditCardSeedStatementInput | None = Field(
        default=None,
        description="Optional confirmed previous statement to seed a new credit card",
    )

    @field_validator("currency_code")
    @classmethod
    def validate_currency_code(cls, value: str) -> str:
        return normalize_currency_code(value)

    @field_validator("card_last4")
    @classmethod
    def validate_card_last4(cls, value: str | None) -> str | None:
        return normalize_card_last4(value)

    @model_validator(mode="after")
    def validate_credit_card_payload(self) -> AccountCreateRequest:
        from vestry.ledger.account_classification import account_classifications

        account_classifications(
            self.account_type,
            liquidity_class=self.liquidity_class,
            debt_class=self.debt_class,
        )
        validate_currency_amount_precision(
            self.opening_balance,
            self.currency_code,
        )
        if self.credit_card is not None:
            for field in (
                "credit_limit",
                "planned_monthly_payment",
            ):
                value = getattr(self.credit_card, field)
                if value is not None:
                    validate_currency_amount_precision(value, self.currency_code)
        if self.seed_statement is not None:
            validate_currency_amount_precision(
                self.seed_statement.statement_balance,
                self.currency_code,
            )
            validate_currency_amount_precision(
                self.seed_statement.minimum_due,
                self.currency_code,
            )
        if (
            self.opening_balance_as_of is not None
            and self.opening_balance_as_of > ledger_business_date()
        ):
            raise ValueError("opening_balance_as_of cannot be in the future")
        if (
            self.credit_card is not None or self.seed_statement is not None
        ) and self.account_type != "credit_card":
            raise ValueError("credit_card metadata requires account_type='credit_card'")
        if self.account_type == "credit_card" and not (
            self.credit_card is not None and self.credit_card.closing_date is not None
        ):
            missing = [
                {"type": "missing", "loc": ("credit_card", field), "input": None}
                for field in ("closing_date", "due_date")
                if self.credit_card is None or getattr(self.credit_card, field) is None
            ]
            if missing:
                raise ValidationError.from_exception_data(type(self).__name__, missing)
        return self


class AccountBalanceChangesResponse(BaseModel):
    """Account-currency balance deltas, including installment exposure.

    These changes are not investment returns.
    """

    as_of: date
    currency: str
    since: date | None = None
    today_amount: float | None = Field(None, allow_inf_nan=False)
    today_percent: float | None = Field(None, allow_inf_nan=False)
    all_time_amount: float = Field(..., allow_inf_nan=False)
    all_time_percent: float | None = Field(None, allow_inf_nan=False)


class AccountResponse(BaseModel):
    """Response schema for account data."""

    model_config = ConfigDict(strict=True)

    id: str = Field(..., description="Ledger account ID")
    name: str = Field(..., description="Account name")
    type: str = Field(
        ..., description="Primary account type (asset, liability, or credit_card)"
    )
    liquidity_class: LiquidityClass | None = None
    debt_class: DebtClass | None = None
    currency_code: str = Field(..., description="Currency code")
    current_balance: float = Field(
        ...,
        allow_inf_nan=False,
        description=(
            "Current balance. For credit cards, this reflects the current exposure "
            "including remaining installment commitments."
        ),
    )
    current_balance_reporting: float | None = Field(
        None,
        allow_inf_nan=False,
        description="Current balance converted to the ledger reporting currency.",
    )
    reporting_currency: str | None = Field(
        None,
        description="Ledger reporting currency used for current_balance_reporting.",
    )
    opening_balance_as_of: date | None = None
    archived_at: datetime | None = Field(
        None,
        description="When this account was archived; null for active accounts.",
    )
    account_role: str | None = Field(None, description="Account role")
    include_net_worth: bool = Field(..., description="Include in net worth")
    is_system: bool = Field(
        default=False,
        description="Whether this account is managed by a Vestry system workflow",
    )
    system_purpose: str | None = Field(
        default=None,
        description="System workflow that owns this account, when applicable",
    )
    managed_by_goal_id: str | None = Field(
        default=None,
        description="Goal that owns this system-managed funding account",
    )
    notes: str | None = Field(None, description="Account notes")
    card_network: CardNetwork = Field(
        ...,
        description=(
            "Payment card brand for UI (visa, mastercard, amex, unionpay, jcb, generic)"
        ),
    )
    card_last4: str | None = Field(
        None,
        description="Safe display-only last four digits of the payment card",
    )
    credit_card: CreditCardProfileResponse | None = Field(
        None,
        description="Credit-card specific profile metadata and derived indicators",
    )
    last_activity_date: date | None = Field(
        None,
        description=(
            "Most recent ledger transaction date where this account is the primary or "
            "counterparty account."
        ),
    )
    balance_changes: AccountBalanceChangesResponse | None = Field(
        None,
        description=(
            "Balance changes in account currency; all-time is relative to the "
            "recorded opening balance. Percent uses the absolute baseline, "
            "or null for a zero baseline."
        ),
    )
    purchase_count_90d: int | None = Field(
        None,
        ge=0,
        description=(
            "Posted expense transaction count over the last 90 "
            "inclusive business dates. Transfers, repayments, void and superseded "
            "revisions are excluded. Null when this read did not load usage."
        ),
    )


class AccountIdentity(BaseModel):
    """Account labels and classification without balance or billing analytics."""

    model_config = ConfigDict(strict=True)

    id: str
    name: str
    type: str
    currency_code: str
    card_network: str = "generic"
    card_last4: str | None = None
    is_system: bool = False
    system_purpose: str | None = None
    managed_by_goal_id: str | None = None


class AccountIdentitiesResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    data: list[AccountIdentity]
    count: int = Field(ge=0)


class AccountArchiveStateResponse(BaseModel):
    """Archive identities for card state; no balance or billing projection."""

    model_config = ConfigDict(strict=True)

    archived_account_ids: list[str]


class AccountListResponse(BaseModel):
    """Typed account collection returned by the canonical list endpoint."""

    model_config = ConfigDict(strict=True)

    data: list[AccountResponse]
    count: int = Field(..., ge=0)


class AccountPreviewTransaction(BaseModel):
    """Small transaction row used in account mention hover previews."""

    model_config = ConfigDict(strict=True)

    id: str
    transaction_type: str
    amount: float
    currency: str
    transaction_date: str
    description: str
    source_account_id: str | None = None
    source_account: str = ""
    destination_account_id: str | None = None
    destination_account: str = ""


class AccountPreviewResponse(BaseModel):
    """Hover preview payload for a strongly-bound account mention."""

    model_config = ConfigDict(strict=True)

    account: AccountResponse
    recent_transactions: list[AccountPreviewTransaction] = Field(default_factory=list)


class AccountUpdateResponse(BaseModel):
    """Response schema for account update operation."""

    model_config = ConfigDict(strict=True)

    success: bool = Field(..., description="Whether the update was successful")
    account: AccountResponse | None = Field(None, description="Updated account data")
    message: str = Field(..., description="Status message")


class AccountCreateResponse(BaseModel):
    """Response schema for account creation."""

    model_config = ConfigDict(strict=True)

    success: bool = Field(..., description="Whether the create was successful")
    account: AccountResponse | None = Field(None, description="Created account data")
    message: str = Field(..., description="Status message")


class AccountDeleteResponse(BaseModel):
    """Response schema for account deletion."""

    model_config = ConfigDict(strict=True)

    success: bool = Field(..., description="Whether delete succeeded")
    message: str = Field(..., description="Status message")


class AccountArchiveResponse(BaseModel):
    """Response schema for account archive and restore operations."""

    model_config = ConfigDict(strict=True)

    success: bool = Field(..., description="Whether the operation succeeded")
    account: AccountResponse = Field(..., description="Updated account data")
    message: str = Field(..., description="Status message")


class AccountActivitySummaryResponse(BaseModel):
    inflow: float
    outflow: float
    month_change_percent: float | None


class AccountBalanceHistoryPoint(BaseModel):
    date: date
    balance: float | None


class AccountBalanceHistoryResponse(BaseModel):
    account_id: str
    currency: str
    covered_from: date | None
    points: list[AccountBalanceHistoryPoint]
