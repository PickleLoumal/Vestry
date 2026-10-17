"""Typed result contracts for read-only Ledger assistant tools and REST adapters."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from functools import cache
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    create_model,
    field_validator,
    model_validator,
)

from vestry.application.services.category_tools import CategoryTreeResponse
from vestry.attribution.scope import scope_fingerprint as compute_scope_fingerprint
from vestry.domain.financial_metrics import assert_finite_numbers
from vestry.ledger.account_classification import DebtClass, LiquidityClass
from vestry.presentation.schemas.accounts import CardNetwork, normalize_card_last4
from vestry.presentation.schemas.installments import (
    InstallmentListResponse,
    InstallmentResponse,
)
from vestry.presentation.schemas.subscriptions import SubscriptionResponse


def _exact_decimal_from_json(value: Any) -> Any:
    """Accept the JSON string form a mode="json" dump produces for Decimal.

    Tool handlers validate their result once and then dump it to JSON before
    the runtime re-validates the same payload against this contract. A strict
    Decimal field would reject its own serialized form, so the contract itself
    must recognize the exact string round-trip. Floats stay rejected: they are
    never an exact financial quantity.
    """

    if isinstance(value, str):
        try:
            return Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("value is not an exact decimal string") from exc
    return value


ExactDecimal = Annotated[Decimal, BeforeValidator(_exact_decimal_from_json)]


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
    amount: float
    count: int


class LedgerReadPeriod(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    mode: str
    start_date: str | None = None
    end_date: str | None = None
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
    amount: float
    currency: str
    transaction_date: str
    description: str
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
    tool_name: Literal["ledger_merchant_spending_summary"]
    as_of: str
    timezone: str
    start_date: str
    end_date: str
    transaction_types: list[Literal["expense"]]
    account_ids: list[str]
    category_ids: list[str]
    currencies: list[str]
    cursor_after_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    cursor_after_rank: int | None = Field(default=None, ge=1)
    cursor_after_merchant_key: str | None = None
    limit: int = Field(ge=1, le=50)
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
    first_transaction_date: str
    last_transaction_date: str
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
    merchants: list[LedgerMerchantSpendingItem] = Field(max_length=50)

    @model_validator(mode="after")
    def validate_counts(self) -> LedgerMerchantSpendingSummaryResponse:
        if self.scope_fingerprint != self.query_scope.scope_fingerprint:
            raise ValueError("merchant spending result scope mismatch")
        if self.returned_merchant_count != len(self.merchants):
            raise ValueError("merchant spending returned count mismatch")
        if self.returned_merchant_count > self.merchant_count:
            raise ValueError("merchant spending returned count exceeds total")
        if self.returned_merchant_count > self.query_scope.limit:
            raise ValueError("merchant spending page exceeds its declared limit")
        if self.has_more != (self.next_cursor is not None):
            raise ValueError("merchant spending continuation metadata is inconsistent")
        return self


StatementPaymentStatus = Literal[
    "payment_required", "forecast_only", "no_payment_required"
]


class LedgerAccountReadItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: str
    name: str
    type: str
    currency_code: str
    current_balance: float
    statement_payment_status: StatementPaymentStatus | None = None
    installment_outstanding_amount: float | None = Field(
        default=None,
        description=(
            "Unposted installment commitments in the account currency. For credit "
            "cards, current_balance is posted ledger balance minus this amount; "
            "net-worth asset breakdowns use posted balances and carry installments "
            "separately as liabilities."
        ),
    )
    opening_balance_as_of: str | None = None
    account_role: str | None = None
    liquidity_class: LiquidityClass | None = None
    debt_class: DebtClass | None = None
    include_net_worth: bool
    is_system: bool = False
    system_purpose: Literal["goal_funding"] | None = None
    managed_by_goal_id: str | None = None
    card_network: CardNetwork = "generic"
    card_last4: str | None = None
    last_activity_date: str | None = None

    @field_validator("card_last4")
    @classmethod
    def validate_card_last4(cls, value: str | None) -> str | None:
        return normalize_card_last4(value)

    @model_validator(mode="after")
    def validate_system_identity(self) -> LedgerAccountReadItem:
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


class LedgerSubscriptionReadItem(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: str
    name: str
    source_url: str | None = None
    amount: float
    currency: str
    frequency: str
    next_due_date: str | None = None
    category_id: str | None = None
    category: str | None = None
    account_id: str
    tags: list[str]
    auto_post: bool
    active: bool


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
    amount: float
    count: int


class LedgerSubscriptionQueryScope(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str = Field(min_length=1)
    entity_scope: str
    as_of: str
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
    as_of: str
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


class SubscriptionSearchScope(LedgerSubscriptionQueryScope):
    query: str


class SubscriptionSearchResponse(LedgerSubscriptionsReadResponse):
    # Search retains the versioned schedule needed by the existing edit flow.
    # Summary and search share count, scope and evidence semantics.
    subscriptions: list[SubscriptionResponse]
    query_scope: SubscriptionSearchScope
    duplicate_groups: list[LedgerSubscriptionDuplicateGroup] = Field(
        default_factory=list
    )


class LedgerInstallmentReadItem(InstallmentResponse):
    category: str | None = None
    account_name: str = ""
    card_network: str = "generic"
    card_last4: str | None = None
    last_scheduled_date: str | None = None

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

    statement_amount: float | None = None
    new_charges: float | None = None
    previous_balance: float | None = None
    payments_credits: float | None = None
    statement_balance: float | None = None
    paid_amount: float | None = None
    excluded_carry_amount: float | None = None
    balance_correction_amount: float | None = None
    cycle_start: str | None = None
    cycle_end: str | None = None
    due_date: str | None = None
    source: str


class LedgerPendingCardStatement(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: str
    account_id: str
    due_date: str
    closing_date: str
    statement_balance: float
    remaining_due: float
    minimum_payment_due: float
    paid_amount: float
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
    period_day_count: int
    observed_day_count: int
    closing_day: int
    credit_limit: ExactDecimal | None
    daily_spend: list[ExactDecimal] | None
    cumulative_spend: list[ExactDecimal] | None
    daily_payments: list[ExactDecimal] | None
    cumulative_payments: list[ExactDecimal] | None
    daily_statement_balances: list[ExactDecimal | None] | None
    projected_cumulative_spend: list[ExactDecimal]
    projected_due_date_amount: ExactDecimal | None
    daily_average_amount: ExactDecimal | None
    exhaustion_day: float | None
    exhaustion_date: str | None


class LedgerStatementHistoryItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: str
    cycle_start_date: str
    closing_date: str
    due_date: str
    previous_balance: ExactDecimal
    new_charges: ExactDecimal
    payments_credits: ExactDecimal
    statement_balance: ExactDecimal
    paid_amount: ExactDecimal
    cash_paid_amount: ExactDecimal
    remaining_due: ExactDecimal
    minimum_payment_due: ExactDecimal
    excluded_carry_amount: ExactDecimal
    excluded_carry_settlement_amount: ExactDecimal = Decimal(0)
    planned_payment_amount: ExactDecimal
    balance_correction_amount: ExactDecimal
    cycle_state: str
    obligation_state: str
    reminder_state: str
    manually_closed: Literal[False]
    carry_forward_disabled: bool
    is_confirmed: bool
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
    closing_date: str
    due_date: str
    statement_balance: ExactDecimal
    remaining_due: ExactDecimal
    minimum_payment_due: ExactDecimal
    paid_amount: ExactDecimal
    cash_paid_amount: ExactDecimal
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
    liquidity_class: LiquidityClass | None = None
    managed_by_goal_id: str | None = None


class LedgerCreditCardPaymentQueryScope(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str
    entity_scope: str
    account_id: str | None
    as_of: str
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
    as_of: str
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
    schedule: dict[str, object]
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
    total_amount: float | None = None
    original_amount: float | None = None
    fee_per_period: float | None = None
    source_transaction_id: str | None = None


class LedgerCardStatementObligationDetail(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    statement_id: str
    source_status: str
    settlement_remaining_due: float
    remaining_due: float
    statement_balance: float | None = None
    minimum_payment_due: float | None = None
    paid_amount: float | None = None
    closing_date: str | None = None
    is_confirmed: bool
    cycle_state: str | None = None
    obligation_state: str | None = None
    reminder_reason: str | None = None
    amount_kind: Literal[
        "settlement_remaining_due", "incremental_statement_remaining_due"
    ]


class _LedgerUpcomingPaymentBase(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True, extra="forbid")

    account_type: str | None = None
    payment_effect: Literal["cash_payment", "debt_charge", "unknown"]
    projected_statement_date: str | None = None
    projected_payment_due_date: str | None = None
    source_id: str
    occurrence_key: str
    name: str
    amount: float
    currency: str
    due_date: str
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
    as_of: str
    horizon_start: str
    horizon_date: str
    timezone: str
    include_overdue: bool
    source_types: list[Literal["installment", "subscription", "card_statement"]]
    scope_fingerprint: str


class LedgerUpcomingPaymentSummary(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    source_type: str
    currency: str
    payment_effect: Literal["cash_payment", "debt_charge", "unknown"]
    amount: float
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
    as_of: str
    horizon_date: str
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
    occurrence_date: str
    status: Literal["due", "posted", "overdue"]
    name: str
    amount: float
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
    start_date: str
    end_date: str
    as_of: str


_LEDGER_READ_TOOL_MODELS: dict[str, type[BaseModel]] = {
    "ledger_categories_read": CategoryTreeResponse,
    "ledger_accounts_read": LedgerAccountsReadResponse,
    "ledger_merchant_spending_summary": LedgerMerchantSpendingSummaryResponse,
    "ledger_subscriptions_read": LedgerSubscriptionsReadResponse,
    "ledger_installments_read": LedgerInstallmentsReadResponse,
    "subscription_search": SubscriptionSearchResponse,
    "ledger_card_statement_read": LedgerCardStatementHistoryReadResponse,
    "ledger_credit_card_payment_options_read": (
        LedgerCreditCardPaymentOptionsReadResponse
    ),
    "ledger_upcoming_payments_read": LedgerUpcomingPaymentsReadResponse,
}


def validate_ledger_tool_producer_result(
    *,
    model: type[BaseModel],
    payload: Any,
) -> dict[str, Any]:
    """Validate the factual result returned directly by a Ledger producer."""

    if not isinstance(payload, dict):
        raise TypeError("Ledger read tool output must be an object")
    assert_finite_numbers(payload, path="result")
    return model.model_validate(payload).model_dump(mode="json")


def ledger_tool_producer_output_schema(
    *,
    model: type[BaseModel],
) -> dict[str, Any]:
    """Return the closed schema owned by a Ledger producer."""

    return model.model_json_schema()


@cache
def _ledger_materialized_result_model(
    model: type[BaseModel],
    tool_name: str,
) -> type[BaseModel]:
    """Build the exact runtime-owned envelope for one Ledger producer model."""

    fields: dict[str, Any] = {
        "evidence": (list[dict[str, Any]], ...),
        "tool_name": (Literal[tool_name], ...),
    }
    if "summary" not in model.model_fields:
        fields["summary"] = (str, Field(min_length=1))
    return create_model(
        f"{model.__name__}Materialized",
        __base__=model,
        **fields,
    )


def ledger_tool_materialized_output_schema(
    *,
    model: type[BaseModel],
    tool_name: str,
) -> dict[str, Any]:
    """Return the closed post-evidence contract for one Ledger tool."""

    return _ledger_materialized_result_model(model, tool_name).model_json_schema()


def validate_ledger_tool_materialized_result(
    *,
    model: type[BaseModel],
    tool_name: str,
    payload: Any,
) -> dict[str, Any]:
    """Validate the runtime-owned evidence envelope for one Ledger result."""

    if not isinstance(payload, dict):
        raise TypeError("Materialized Ledger read tool output must be an object")
    assert_finite_numbers(payload, path="result")
    return (
        _ledger_materialized_result_model(model, tool_name)
        .model_validate(payload)
        .model_dump(mode="json")
    )


def validate_ledger_read_tool_result(
    tool_name: str,
    payload: Any,
) -> dict[str, Any]:
    """Validate one factual Ledger read through its sole typed result contract."""

    model = _LEDGER_READ_TOOL_MODELS.get(tool_name)
    if model is None:
        raise ValueError(f"unsupported Ledger read tool contract: {tool_name}")
    return validate_ledger_tool_producer_result(
        model=model,
        payload=payload,
    )


def ledger_read_tool_output_schema(tool_name: str) -> dict[str, Any]:
    """Return the strict JSON Schema advertised by a Ledger read ToolDef."""

    model = _LEDGER_READ_TOOL_MODELS.get(tool_name)
    if model is None:
        raise ValueError(f"unsupported Ledger read tool contract: {tool_name}")
    return ledger_tool_producer_output_schema(model=model)


def validate_ledger_read_materialized_tool_result(
    tool_name: str,
    payload: Any,
) -> dict[str, Any]:
    """Validate a factual Ledger read after runtime evidence materialization."""

    model = _LEDGER_READ_TOOL_MODELS.get(tool_name)
    if model is None:
        raise ValueError(f"unsupported Ledger read tool contract: {tool_name}")
    return validate_ledger_tool_materialized_result(
        model=model,
        tool_name=tool_name,
        payload=payload,
    )


def ledger_read_tool_materialized_output_schema(tool_name: str) -> dict[str, Any]:
    """Return the exact post-evidence schema for a Ledger read ToolDef."""

    model = _LEDGER_READ_TOOL_MODELS.get(tool_name)
    if model is None:
        raise ValueError(f"unsupported Ledger read tool contract: {tool_name}")
    return ledger_tool_materialized_output_schema(model=model, tool_name=tool_name)
