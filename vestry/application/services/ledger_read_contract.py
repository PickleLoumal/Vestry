"""Typed financial read contracts shared by domain services and REST adapters."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from vestry.attribution.scope import scope_fingerprint as compute_scope_fingerprint
from vestry.financial_types import ExactDecimal
from vestry.ledger.account_classification import AccountType, DebtClass
from vestry.presentation.schemas.accounts import (
    CardNetwork,
    CreditCardProfileResponse,
    normalize_card_last4,
)
from vestry.presentation.schemas.installments import (
    InstallmentListResponse,
    InstallmentMoney,
    InstallmentPaymentRate,
    InstallmentResponse,
)
from vestry.presentation.schemas.subscriptions import (
    SubscriptionResponse,
    SubscriptionScheduleRevisionResponse,
)
from vestry.temporal_types import BusinessDate

STATEMENT_COMPONENT_DEFINITIONS = {
    "previous_balance": (
        "Opening carried balance after the effective carry policy; it need not "
        "equal the previous row's closing balance when carry is excluded"
    ),
    "new_charges": "Gross new charges in this cycle, before payments and corrections",
    "payments_credits": (
        "In-cycle cash payments plus non-cash statement credits; excludes balance "
        "corrections and post-closing settlement"
    ),
    "cycle_cash_payments": (
        "Cash payment activity dated within this cycle; a component of "
        "payments_credits, not additional settlement"
    ),
    "statement_credit_amount": (
        "Non-cash credits dated within this cycle; a component of payments_credits, "
        "not a second payment"
    ),
    "balance_correction_amount": (
        "Signed in-cycle balance corrections; positive values reduce debt. "
        "Separate from payments_credits and cash payments"
    ),
    "balance_basis_adjustment": (
        "Component subtotal minus the canonical ledger-based closing basis, "
        "before a new issuer confirmation; not a payment or new charge"
    ),
    "ledger_difference": (
        "Issuer-confirmation anchor offset from ledger debt, carried through "
        "later cycles; null when ledger coverage is unavailable, not a cash flow"
    ),
    "statement_balance": (
        "Cycle closing balance, projected while open; positive is debt and "
        "negative is credit. With is_confirmed=false, computed from ledger "
        "opening balances, journal activity, corrections and carried confirmation "
        "offsets. With is_confirmed=true, uses this cycle's recorded issuer "
        "closing-balance confirmation. Payments after closing settle the balance "
        "without changing that closing amount"
    ),
    "remaining_due": (
        "Unsettled portion of the statement balance after payments, credits "
        "and corrections allocated to that bill; excluded old debt is not paid twice"
    ),
    "settled_amount": (
        "Debt reduction allocated to this statement after closing, including cash "
        "payments, applicable credits and statement corrections; capped at its "
        "balance. A purchase conversion applies only to bills containing that purchase"
    ),
    "cash_paid_amount": (
        "Cash payments after closing, in card currency; "
        "used to satisfy the minimum payment"
    ),
    "minimum_payment_due": "Minimum payment requirement for this statement",
    "excluded_carry_settlement_amount": (
        "In-cycle settlement applied to excluded old carry, added back when "
        "reconciling "
        "this bill from previous_balance plus charges minus raw payments and credits"
    ),
    "excluded_carry_amount": (
        "Signed older balance excluded at this derived snapshot date, already "
        "removed from statement_balance; never subtract it again from remaining_due. "
        "Zero does not identify the per-statement carry-forward switch state"
    ),
}


class LedgerAccountIdentitySnapshot(BaseModel):
    """Account identity captured with a ledger read result."""

    model_config = ConfigDict(strict=True, extra="forbid")

    account_id: str
    account_name: str
    card_network: CardNetwork
    card_last4: str | None = None

    @field_validator("card_last4")
    @classmethod
    def validate_card_last4(cls, value: str | None) -> str | None:
        return normalize_card_last4(value)


class LedgerCurrencyTotal(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    currency: str
    amount: ExactDecimal
    count: int


class LedgerReadPeriod(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    mode: str
    start_date: BusinessDate | None = None
    end_date: BusinessDate | None = None
    timezone: str


class LedgerRecentSpendingMatch(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    query: str
    strategy: str
    matched_count: int
    matched_terms: list[str] = Field(default_factory=list)
    candidate_source: str


class LedgerRecentSpendingItem(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: str
    amount: ExactDecimal
    currency: str
    transaction_date: BusinessDate
    description: str
    notes: str | None = None
    source_account_id: str | None = None
    source_account: str | None = None
    destination_account_id: str | None = None
    destination_account: str | None = None
    category_id: str | None = None
    category: str | None = None
    tags: list[str] = Field(default_factory=list)


class LedgerRecentSpendingReadResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    items: list[LedgerRecentSpendingItem]
    total: int
    limit: int
    match: LedgerRecentSpendingMatch | None = None
    currency_totals: list[LedgerCurrencyTotal]
    period: LedgerReadPeriod


class LedgerMerchantSpendingQueryScope(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str
    entity_scope: str
    relation: Literal["merchant"]
    as_of: BusinessDate
    timezone: str
    start_date: BusinessDate
    end_date: BusinessDate
    transaction_types: list[Literal["expense"]]
    account_ids: list[str]
    category_ids: list[str]
    currencies: list[str]
    cursor_after_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    cursor_after_rank: int | None = Field(default=None, ge=1)
    cursor_after_merchant_key: str | None = None
    limit: int | None = Field(default=None, ge=1)
    query_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope_fingerprint: str

    @model_validator(mode="after")
    def validate_fingerprint(self) -> LedgerMerchantSpendingQueryScope:
        cursor_values = (
            self.cursor_after_currency,
            self.cursor_after_rank,
            self.cursor_after_merchant_key,
        )
        if any(value is None for value in cursor_values) and any(
            value is not None for value in cursor_values
        ):
            raise ValueError("merchant spending cursor boundary is incomplete")
        expected_query_fingerprint = compute_scope_fingerprint(
            self.model_dump(
                exclude={
                    "cursor_after_currency",
                    "cursor_after_rank",
                    "cursor_after_merchant_key",
                    "limit",
                    "query_fingerprint",
                    "scope_fingerprint",
                }
            )
        )
        if self.query_fingerprint != expected_query_fingerprint:
            raise ValueError("merchant spending query fingerprint mismatch")
        expected = compute_scope_fingerprint(
            self.model_dump(exclude={"scope_fingerprint"})
        )
        if self.scope_fingerprint != expected:
            raise ValueError("merchant spending scope fingerprint mismatch")
        return self


class LedgerMerchantSpendingItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    rank: int = Field(ge=1)
    merchant_key: str
    merchant: str
    currency: str
    total_amount: str
    transaction_count: int = Field(ge=1)
    average_amount: str
    minimum_amount: str
    maximum_amount: str
    first_transaction_date: BusinessDate
    last_transaction_date: BusinessDate
    is_repeated: bool


class LedgerMerchantCurrencyTotal(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    currency: str
    amount: str
    count: int = Field(ge=1)


class LedgerMerchantSpendingSummaryResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    availability: Literal["available"]
    summary_text: str
    query_scope: LedgerMerchantSpendingQueryScope
    scope_fingerprint: str
    source_revision: str
    matched_transaction_count: int = Field(ge=0)
    merchant_count: int = Field(ge=0)
    returned_merchant_count: int = Field(ge=0)
    next_cursor: str | None = None
    has_more: bool
    excluded_unidentified_count: int = Field(ge=0)
    currency_totals: list[LedgerMerchantCurrencyTotal]
    merchants: list[LedgerMerchantSpendingItem]

    @model_validator(mode="after")
    def validate_counts(self) -> LedgerMerchantSpendingSummaryResponse:
        if self.scope_fingerprint != self.query_scope.scope_fingerprint:
            raise ValueError("merchant spending result scope mismatch")
        if self.returned_merchant_count != len(self.merchants):
            raise ValueError("merchant spending returned count mismatch")
        if self.returned_merchant_count > self.merchant_count:
            raise ValueError("merchant spending returned count exceeds total")
        if (
            self.query_scope.limit is not None
            and self.returned_merchant_count > self.query_scope.limit
        ):
            raise ValueError("merchant spending page exceeds its declared limit")
        if self.has_more != (self.next_cursor is not None):
            raise ValueError("merchant spending continuation metadata is inconsistent")
        return self


StatementPaymentStatus = Literal[
    "payment_required", "forecast_only", "no_payment_required"
]


class LedgerAccountPosition(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: str
    name: str
    type: AccountType
    currency_code: str
    posted_balance: ExactDecimal = Field(
        json_schema_extra={"currency_field": "currency_code"},
        description=(
            "Posted journal balance in currency_code, including the opening "
            "balance as of the observation date. This is the account position "
            "used for net worth. Positive credit-card balances are accounting "
            "credits; negative balances are liabilities. Unposted installment "
            "commitments and statement settlement amounts are separate measures."
        ),
    )
    current_balance: ExactDecimal = Field(
        json_schema_extra={"currency_field": "currency_code"},
        description=(
            "Current balance in currency_code. For credit cards this is posted "
            "ledger balance minus unposted installment commitments: positive means "
            "overpayment, negative means accounting liability. It is not the "
            "statement amount due or the posted balance used by net-worth positions."
        ),
    )
    opening_balance_as_of: BusinessDate | None = None

    is_liquid: bool = Field(
        default=False,
        description=(
            "Whether the account is designated as liquid. Only positive balances "
            "of included asset accounts contribute to liquid assets. This flag "
            "does not establish a specific withdrawal date or investment risk."
        ),
    )
    debt_class: DebtClass | None = None
    include_net_worth: bool
    is_system: bool = False
    system_purpose: Literal["goal_funding"] | None = None
    managed_by_goal_id: str | None = None
    card_network: CardNetwork = "generic"
    card_last4: str | None = None
    last_activity_date: BusinessDate | None = None

    @field_validator("card_last4")
    @classmethod
    def validate_card_last4(cls, value: str | None) -> str | None:
        return normalize_card_last4(value)

    @model_validator(mode="after")
    def validate_system_identity(self) -> LedgerAccountPosition:
        if self.is_system != (self.system_purpose is not None):
            raise ValueError("ledger account system identity is inconsistent")
        if (
            self.managed_by_goal_id is not None
            and self.is_system
            and self.system_purpose != "goal_funding"
        ):
            raise ValueError(
                "only virtual Goal funding accounts can be system-managed by a Goal"
            )
        return self


class LedgerAccountReadItem(LedgerAccountPosition):
    statement_payment_status: StatementPaymentStatus | None = None
    installment_outstanding_amount: ExactDecimal | None = Field(
        default=None,
        json_schema_extra={"currency_field": "currency_code"},
        description=(
            "Unposted installment commitments in the account currency. For credit "
            "cards, current_balance is posted ledger balance minus this amount; "
            "net-worth asset breakdowns use posted balances and carry installments "
            "separately as liabilities."
        ),
    )


class CreatedAccountRecord(LedgerAccountPosition):
    """Fields returned by the repository at account creation."""

    archived_at: datetime | None
    notes: str | None
    credit_card: CreditCardProfileResponse | None


class LedgerAccountsReadResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    accounts: list[LedgerAccountReadItem]
    count: int
    query_scope: dict[str, Any]

    @model_validator(mode="after")
    def validate_count(self) -> LedgerAccountsReadResponse:
        if self.count != len(self.accounts):
            raise ValueError("ledger account count does not match accounts")
        return self


class LedgerSubscriptionReadItem(SubscriptionResponse, LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True, extra="forbid")

    amount: ExactDecimal = Field(
        description="Contract charge for one recurrence, in the contract currency.",
        json_schema_extra={
            "label": "Contract charge per occurrence",
            "currency_field": "currency",
            "measure": "cash_flow_amount",
            "per_unit_field": "frequency",
            "per_unit_values": {
                "daily": "day",
                "weekly": "week",
                "monthly": "month",
                "quarterly": "quarter",
                "yearly": "year",
                "annual": "year",
            },
        },
    )
    frequency: str
    category_name: str | None = Field(
        default=None, description="Stored leaf category name."
    )
    category_path: str | None = Field(
        default=None,
        description=(
            "Stored category hierarchy; null means unclassified, "
            "not a model-inferred category."
        ),
    )


class LedgerSubscriptionDuplicateGroup(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    group_id: str
    reason: str
    subscriptions: list[LedgerSubscriptionReadItem]


class LedgerSubscriptionFrequencyTotal(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    active: bool
    frequency: str
    currency: str
    amount: ExactDecimal
    count: int


class LedgerSubscriptionQueryScope(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    relational_predicates: list[dict[str, Any]] = Field(default_factory=list)

    ledger_id: str = Field(min_length=1)
    entity_scope: str
    as_of: BusinessDate
    timezone: str
    active_only: bool
    scope_fingerprint: str

    @model_validator(mode="after")
    def validate_scope(self) -> LedgerSubscriptionQueryScope:
        if self.entity_scope != f"ledger:{self.ledger_id}":
            raise ValueError("subscription scope must identify its ledger")
        if self.scope_fingerprint != compute_scope_fingerprint(
            self.model_dump(exclude={"scope_fingerprint"})
        ):
            raise ValueError("subscription scope fingerprint mismatch")
        return self


class LedgerSubscriptionsReadResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    subscriptions: list[LedgerSubscriptionReadItem]
    count: int
    state_counts: dict[Literal["active", "paused"], int] = Field(default_factory=dict)
    active_only: bool
    as_of: BusinessDate
    query_scope: LedgerSubscriptionQueryScope
    scope_fingerprint: str
    duplicate_groups: list[LedgerSubscriptionDuplicateGroup]
    frequency_currency_totals: list[LedgerSubscriptionFrequencyTotal] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def validate_count(self) -> LedgerSubscriptionsReadResponse:
        if self.scope_fingerprint != self.query_scope.scope_fingerprint:
            raise ValueError("subscription response scope fingerprint mismatch")
        if (self.as_of, self.active_only) != (
            self.query_scope.as_of,
            self.query_scope.active_only,
        ):
            raise ValueError("subscription response scope mismatch")
        if self.count != len(self.subscriptions):
            raise ValueError("subscription count does not match subscriptions")
        if self.state_counts:
            active = sum(item.active for item in self.subscriptions)
            if self.state_counts != {"active": active, "paused": self.count - active}:
                raise ValueError("subscription state counts do not match subscriptions")
        return self


class LedgerInstallmentReadItem(InstallmentResponse):
    category: str | None = None
    category_name: str | None = None
    category_path: str | None = None
    installments_paid: int = Field(
        description=(
            "Periods covered by recorded schedule progress, "
            "including historical reports."
        ),
        json_schema_extra={"label": "Recorded completed periods"},
    )
    paid_amount: InstallmentMoney = Field(
        description=(
            "Scheduled amount covered by recorded progress; "
            "not a sum of cash repayments."
        ),
        json_schema_extra={"label": "Recorded schedule progress amount"},
    )
    remaining_amount: InstallmentMoney = Field(
        description=(
            "Remaining scheduled principal and fees at the current recorded progress."
        ),
        json_schema_extra={"label": "Remaining scheduled total"},
    )
    regular_payment_amount: InstallmentPaymentRate = Field(
        description=(
            "Contract amount for a regular period, before any exceptional final period."
        ),
        json_schema_extra={"label": "Scheduled amount per period"},
    )
    account_name: str = ""
    card_network: str = "generic"
    card_last4: str | None = None
    last_scheduled_date: BusinessDate | None = None

    @model_validator(mode="after")
    def validate_last_scheduled_date(self) -> LedgerInstallmentReadItem:
        if self.last_scheduled_date is not None and (
            not self.schedule or self.last_scheduled_date != self.schedule[-1].due_date
        ):
            raise ValueError("last scheduled date does not match canonical schedule")
        return self


class LedgerInstallmentsReadResponse(InstallmentListResponse):
    items: list[LedgerInstallmentReadItem]
    active_only: bool
    query_scope: dict[str, Any]
    status_counts: dict[
        Literal["active", "completed", "cancelled", "needs_repair"], int
    ] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_status_counts(self) -> LedgerInstallmentsReadResponse:
        if self.status_counts and self.status_counts != {
            status: sum(item.status == status for item in self.items)
            for status in ("active", "completed", "cancelled", "needs_repair")
        }:
            raise ValueError("installment status counts do not match plans")
        return self


class LedgerCardStatementForecast(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    statement_amount: ExactDecimal | None = None
    new_charges: ExactDecimal | None = None
    previous_balance: ExactDecimal | None = None
    payments_credits: ExactDecimal | None = None
    statement_balance: ExactDecimal | None = None
    settled_amount: ExactDecimal | None = None
    excluded_carry_amount: ExactDecimal | None = None
    balance_correction_amount: ExactDecimal | None = None
    cycle_start: BusinessDate | None = None
    cycle_end: BusinessDate | None = None
    due_date: BusinessDate | None = None
    source: str


class LedgerPendingCardStatement(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: str
    account_id: str
    due_date: BusinessDate
    closing_date: BusinessDate
    statement_balance: ExactDecimal
    remaining_due: ExactDecimal
    minimum_payment_due: ExactDecimal
    settled_amount: ExactDecimal
    status: str
    source: str
    is_confirmed: bool


class LedgerCardStatementPreviewItem(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True, extra="forbid")

    currency: str
    forecast: LedgerCardStatementForecast
    pending_statement: LedgerPendingCardStatement | None = None


class LedgerCardStatementReadResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    cards: list[LedgerCardStatementPreviewItem]
    count: int
    query_scope: dict[str, Any]

    @model_validator(mode="after")
    def validate_count(self) -> LedgerCardStatementReadResponse:
        if self.count != len(self.cards):
            raise ValueError("card statement count does not match cards")
        return self


class LedgerCardCycleSpendingProgress(BaseModel):
    """Canonical chart series; projections are estimates, never amounts due."""

    model_config = ConfigDict(strict=True, extra="forbid")

    as_of_date: str
    period_day_count: int = Field(json_schema_extra={"unit": "day"})
    observed_day_count: int = Field(json_schema_extra={"unit": "day"})
    closing_day: int = Field(
        json_schema_extra={"unit": "count", "measure": "calendar_day"}
    )
    credit_limit: ExactDecimal | None
    daily_spend: list[ExactDecimal] | None
    cumulative_spend: list[ExactDecimal] | None
    daily_payments: list[ExactDecimal] | None
    cumulative_payments: list[ExactDecimal] | None
    daily_statement_balances: list[ExactDecimal | None] | None
    projected_cumulative_spend: list[ExactDecimal]
    projected_due_date_amount: ExactDecimal | None
    daily_average_amount: ExactDecimal | None
    exhaustion_day: float | None = Field(json_schema_extra={"unit": "day"})
    exhaustion_date: str | None


class LedgerStatementHistoryItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: str
    cycle_start_date: BusinessDate
    closing_date: BusinessDate
    due_date: BusinessDate
    previous_balance: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["previous_balance"]
    )
    new_charges: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["new_charges"]
    )
    payments_credits: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["payments_credits"]
    )
    cycle_cash_payments: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["cycle_cash_payments"]
    )
    statement_credit_amount: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["statement_credit_amount"]
    )
    balance_basis_adjustment: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["balance_basis_adjustment"]
    )
    ledger_difference: ExactDecimal | None = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["ledger_difference"]
    )
    statement_balance: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["statement_balance"]
    )
    settled_amount: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["settled_amount"]
    )
    cash_paid_amount: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["cash_paid_amount"]
    )
    remaining_due: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["remaining_due"]
    )
    minimum_payment_due: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["minimum_payment_due"]
    )
    excluded_carry_amount: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["excluded_carry_amount"]
    )
    excluded_carry_settlement_amount: ExactDecimal = Field(
        default=Decimal(0),
        description=STATEMENT_COMPONENT_DEFINITIONS["excluded_carry_settlement_amount"],
    )
    balance_correction_amount: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["balance_correction_amount"]
    )
    cycle_state: str
    obligation_state: str
    reminder_state: str
    manually_closed: Literal[False]
    carry_forward_disabled: bool
    is_confirmed: bool = Field(
        description=(
            "Whether this cycle has a recorded issuer closing-balance confirmation. "
            "False identifies a closing balance computed from ledger records. "
            "Payments and remaining_due are computed from ledger activity "
            "in both cases."
        )
    )
    payment_attribution_basis: str
    is_current: bool = False
    payment_eligible: bool = False
    spending_progress: LedgerCardCycleSpendingProgress | None = None


class LedgerCardStatementHistoryItem(LedgerAccountIdentitySnapshot):
    statement_payment_status: StatementPaymentStatus
    currency: str
    statements: list[LedgerStatementHistoryItem]
    visible_statement_count: int = Field(ge=0)


class LedgerCardStatementHistoryReadResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    cards: list[LedgerCardStatementHistoryItem]
    count: int = Field(ge=0)
    visible_statement_count: int = Field(ge=0)
    query_scope: dict[str, Any]

    @model_validator(mode="after")
    def validate_count(self) -> LedgerCardStatementHistoryReadResponse:
        if self.count != len(self.cards):
            raise ValueError("card statement count does not match cards")
        return self


class LedgerCreditCardPaymentStatement(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    statement_id: str
    closing_date: BusinessDate
    due_date: BusinessDate
    statement_balance: ExactDecimal
    remaining_due: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["remaining_due"]
    )
    minimum_payment_due: ExactDecimal
    settled_amount: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["settled_amount"]
    )
    cash_paid_amount: ExactDecimal = Field(
        description=STATEMENT_COMPONENT_DEFINITIONS["cash_paid_amount"]
    )
    is_confirmed: bool
    cycle_state: Literal["open", "naturally_closed"]
    obligation_state: Literal["forecast", "unpaid", "partially_paid"]
    payment_attribution_basis: Literal["posting_date"]
    reminder_state: str
    reminder_reason: str
    recommendation_allowed: bool
    payment_eligible: Literal[True]
    payment_snapshot_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class LedgerCreditCardPaymentCard(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True, extra="forbid")

    currency: str
    default_funding_account_id: str | None = None
    payable_statements: list[LedgerCreditCardPaymentStatement]


class LedgerCreditCardFundingAccount(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    account_id: str
    account_name: str
    currency: str
    current_balance: ExactDecimal
    is_liquid: bool = False
    managed_by_goal_id: str | None = None


class LedgerCreditCardPaymentQueryScope(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str
    entity_scope: str
    account_id: str | None
    as_of: BusinessDate
    timezone: str
    source_types: list[Literal["credit_card_statement", "asset_account"]]
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_scope_fingerprint(self) -> LedgerCreditCardPaymentQueryScope:
        expected = compute_scope_fingerprint(
            self.model_dump(exclude={"scope_fingerprint"}, mode="json")
        )
        if self.scope_fingerprint != expected:
            raise ValueError("credit-card payment query scope fingerprint is invalid")
        return self


class LedgerCreditCardPaymentAvailability(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    state: Literal["available", "partial", "unavailable"]
    reason: str | None = None
    issues: list[dict[str, Any]] = Field(default_factory=list)


class LedgerCreditCardPaymentOptionsReadResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    availability: LedgerCreditCardPaymentAvailability
    query_scope: LedgerCreditCardPaymentQueryScope
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    as_of: BusinessDate
    timezone: str
    cards: list[LedgerCreditCardPaymentCard]
    card_count: int
    funding_accounts: list[LedgerCreditCardFundingAccount]
    funding_account_count: int

    @model_validator(mode="after")
    def validate_scope_identity(self) -> LedgerCreditCardPaymentOptionsReadResponse:
        if self.scope_fingerprint != self.query_scope.scope_fingerprint:
            raise ValueError("credit-card payment scope fingerprint mismatch")
        if self.as_of != self.query_scope.as_of:
            raise ValueError("credit-card payment as_of scope mismatch")
        if self.timezone != self.query_scope.timezone:
            raise ValueError("credit-card payment timezone scope mismatch")
        if self.card_count != len(self.cards):
            raise ValueError("credit-card payment card count mismatch")
        if self.funding_account_count != len(self.funding_accounts):
            raise ValueError("credit-card payment funding account count mismatch")
        return self


class LedgerSubscriptionObligationDetail(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    frequency: str
    source_status: str
    category_id: str | None = None
    category_name: str | None = None
    category_path: str | None = None
    tags: list[str] = Field(default_factory=list)
    auto_post: bool
    schedule: SubscriptionScheduleRevisionResponse
    source_url: str | None = None
    active: bool


class LedgerInstallmentObligationDetail(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    frequency: str
    source_status: str
    category_id: str | None = None
    category_name: str | None = None
    category_path: str | None = None
    tags: list[str] = Field(default_factory=list)
    auto_post: bool
    exclude_from_budget: bool
    exclude_from_ei: bool
    payment_number: int
    installments_total: int
    installments_paid: int
    remaining_payments: int
    total_amount: ExactDecimal | None = None
    original_amount: ExactDecimal | None = None
    fee_per_period: ExactDecimal | None = None
    source_transaction_id: str | None = None


class LedgerCardStatementObligationDetail(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    statement_id: str
    source_status: str
    settlement_remaining_due: ExactDecimal
    remaining_due: ExactDecimal
    statement_balance: ExactDecimal | None = None
    minimum_payment_due: ExactDecimal | None = None
    settled_amount: ExactDecimal | None = None
    closing_date: BusinessDate | None = None
    is_confirmed: bool
    cycle_state: str | None = None
    obligation_state: str | None = None
    reminder_reason: str | None = None
    amount_kind: Literal[
        "settlement_remaining_due", "incremental_statement_remaining_due"
    ]


class _LedgerUpcomingPaymentBase(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True, extra="forbid")

    account_type: AccountType | None = None
    payment_effect: Literal["cash_payment", "debt_charge", "unknown"]
    projected_statement_date: BusinessDate | None = None
    projected_payment_due_date: BusinessDate | None = None
    source_id: str
    occurrence_key: str
    name: str
    amount: ExactDecimal
    currency: str
    due_date: BusinessDate
    status: Literal["upcoming", "due", "overdue"]
    scope_fingerprint: str


class LedgerSubscriptionUpcomingPaymentItem(_LedgerUpcomingPaymentBase):
    source_type: Literal["subscription"]
    detail_snapshot: LedgerSubscriptionObligationDetail


class LedgerInstallmentUpcomingPaymentItem(_LedgerUpcomingPaymentBase):
    source_type: Literal["installment"]
    detail_snapshot: LedgerInstallmentObligationDetail


class LedgerCardStatementUpcomingPaymentItem(_LedgerUpcomingPaymentBase):
    source_type: Literal["card_statement"]
    detail_snapshot: LedgerCardStatementObligationDetail


LedgerUpcomingPaymentItem = Annotated[
    LedgerSubscriptionUpcomingPaymentItem
    | LedgerInstallmentUpcomingPaymentItem
    | LedgerCardStatementUpcomingPaymentItem,
    Field(discriminator="source_type"),
]


class LedgerObligationQueryScope(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str
    entity_scope: str
    as_of: BusinessDate
    horizon_start: BusinessDate
    horizon_date: BusinessDate
    timezone: str
    include_overdue: bool
    source_types: list[Literal["installment", "subscription", "card_statement"]]
    scope_fingerprint: str


class LedgerUpcomingPaymentSummary(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    source_type: str
    currency: str
    payment_effect: Literal["cash_payment", "debt_charge", "unknown"]
    amount: ExactDecimal
    count: int


class LedgerObligationProjectionIssue(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    source_type: Literal["installment", "subscription", "card_statement"]
    source_id: str | None = None
    code: str
    reason: str


class LedgerObligationAvailability(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    state: Literal["available", "partial", "unavailable"]
    reason: str | None = None
    issues: list[LedgerObligationProjectionIssue] = Field(default_factory=list)


class LedgerUpcomingPaymentsReadResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    availability: LedgerObligationAvailability
    obligations: list[LedgerUpcomingPaymentItem]
    count: int
    horizon_days: int
    include_overdue: bool
    as_of: BusinessDate
    horizon_date: BusinessDate
    timezone: str
    source_types: list[Literal["installment", "subscription", "card_statement"]]
    scope_fingerprint: str
    query_scope: LedgerObligationQueryScope
    source_currency_totals: list[LedgerUpcomingPaymentSummary]

    @model_validator(mode="after")
    def validate_scope_identity(self) -> LedgerUpcomingPaymentsReadResponse:
        if self.count != len(self.obligations):
            raise ValueError("upcoming payment count does not match obligations")
        if self.scope_fingerprint != self.query_scope.scope_fingerprint:
            raise ValueError("upcoming payment scope fingerprint mismatch")
        for field_name in (
            "as_of",
            "horizon_date",
            "timezone",
            "include_overdue",
            "source_types",
        ):
            if getattr(self, field_name) != getattr(self.query_scope, field_name):
                raise ValueError(f"upcoming payment {field_name} scope mismatch")
        return self


class LedgerPaymentOccurrenceItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    source_type: Literal["installment", "subscription"]
    source_id: str
    occurrence_date: BusinessDate
    status: Literal["due", "posted", "overdue"]
    name: str
    amount: ExactDecimal
    currency: str
    account_id: str
    category_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    payment_number: int | None = None
    installments_total: int | None = None
    transaction_id: str | None = None


class LedgerPaymentOccurrencesReadResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    items: list[LedgerPaymentOccurrenceItem]
    count: int
    start_date: BusinessDate
    end_date: BusinessDate
    as_of: BusinessDate
