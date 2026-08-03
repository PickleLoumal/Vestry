"""Response schemas for read-only ledger assistant tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.attribution.scope import scope_fingerprint as compute_scope_fingerprint
from vestry.presentation.schemas.accounts import CardNetwork, normalize_card_last4


class LedgerAccountIdentitySnapshot(BaseModel):
    """Account identity captured with a ledger read result."""

    model_config = ConfigDict(strict=True)

    account_id: str
    account_name: str
    card_network: CardNetwork
    card_last4: str | None = None

    @field_validator("card_last4")
    @classmethod
    def validate_card_last4(cls, value: str | None) -> str | None:
        return normalize_card_last4(value)


class LedgerCurrencyTotal(BaseModel):
    model_config = ConfigDict(strict=True)

    currency: str
    amount: float
    count: int


class LedgerReadPeriod(BaseModel):
    model_config = ConfigDict(strict=True)

    mode: str
    start_date: str | None = None
    end_date: str | None = None
    timezone: str


class LedgerRecentSpendingMatch(BaseModel):
    model_config = ConfigDict(strict=True)

    query: str
    strategy: str
    matched_count: int
    matched_terms: list[str] = Field(default_factory=list)
    candidate_source: str


class LedgerRecentSpendingItem(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True)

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
    model_config = ConfigDict(strict=True)

    items: list[LedgerRecentSpendingItem]
    total: int
    limit: int
    match: LedgerRecentSpendingMatch | None = None
    currency_totals: list[LedgerCurrencyTotal]
    period: LedgerReadPeriod


class LedgerAccountRepaymentSummary(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True)

    currency: str
    due_date: str | None = None
    amount_due: float | None = None
    minimum_payment_due: float | None = None
    status: str
    source: str
    amount_kind: Literal["open_cycle_forecast", "settlement_remaining_due"]
    recommendation_allowed: bool


class LedgerAccountReadItem(BaseModel):
    model_config = ConfigDict(strict=False)

    id: str
    name: str
    type: str
    currency_code: str
    current_balance: float
    current_balance_reporting: float | None = None
    reporting_currency: str | None = None
    account_role: str | None = None
    include_net_worth: bool
    notes: str | None = None
    card_network: CardNetwork = "generic"
    card_last4: str | None = None
    credit_card: dict[str, Any] | None = None
    last_activity_date: str | None = None
    repayment_summary: LedgerAccountRepaymentSummary | None = None

    @field_validator("card_last4")
    @classmethod
    def validate_card_last4(cls, value: str | None) -> str | None:
        return normalize_card_last4(value)


class LedgerAccountsReadResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    accounts: list[LedgerAccountReadItem]
    count: int
    credit_card_repayment_summaries: list[LedgerAccountRepaymentSummary]


class LedgerSubscriptionReadItem(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=False, extra="allow")

    id: str
    name: str
    amount: float
    currency: str


class LedgerSubscriptionDuplicateGroup(BaseModel):
    model_config = ConfigDict(strict=False)

    group_id: str
    reason: str
    subscriptions: list[LedgerSubscriptionReadItem]


class LedgerSubscriptionFrequencyTotal(BaseModel):
    model_config = ConfigDict(strict=True)

    frequency: str
    currency: str
    amount: float
    count: int


class LedgerSubscriptionsReadResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    subscriptions: list[LedgerSubscriptionReadItem]
    count: int
    active_only: bool
    as_of: str
    duplicate_groups: list[LedgerSubscriptionDuplicateGroup]
    frequency_currency_totals: list[LedgerSubscriptionFrequencyTotal] = Field(
        default_factory=list
    )


class LedgerCardStatementForecast(BaseModel):
    model_config = ConfigDict(strict=True)

    statement_amount: float | None = None
    new_charges: float | None = None
    cycle_start: str | None = None
    cycle_end: str | None = None
    due_date: str | None = None
    source: str


class LedgerPendingCardStatement(BaseModel):
    model_config = ConfigDict(strict=False)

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
    model_config = ConfigDict(strict=True)

    currency: str
    forecast: LedgerCardStatementForecast
    pending_statement: LedgerPendingCardStatement | None = None


class LedgerCardStatementReadResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    cards: list[LedgerCardStatementPreviewItem]
    count: int


class LedgerCreditCardPaymentStatement(BaseModel):
    model_config = ConfigDict(strict=True)

    statement_id: str
    closing_date: str
    due_date: str
    statement_balance: float
    remaining_due: float
    minimum_payment_due: float
    effective_paid_amount: float
    cycle_state: Literal["naturally_closed", "manually_closed"]
    obligation_state: Literal["unpaid", "partially_paid"]
    payment_attribution_basis: Literal["effective_fifo_allocated"]
    reminder_state: str
    reminder_reason: str
    recommendation_allowed: bool
    payment_eligible: Literal[True]
    payment_snapshot_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class LedgerCreditCardPaymentCard(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True)

    currency: str
    default_funding_account_id: str | None = None
    payable_statements: list[LedgerCreditCardPaymentStatement]


class LedgerCreditCardFundingAccount(BaseModel):
    model_config = ConfigDict(strict=True)

    account_id: str
    account_name: str
    currency: str
    current_balance: float


class LedgerCreditCardPaymentQueryScope(BaseModel):
    model_config = ConfigDict(strict=True)

    ledger_id: str
    entity_scope: str
    account_id: str | None = None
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
    model_config = ConfigDict(strict=True)

    state: Literal["available", "partial", "unavailable"]
    reason: str | None = None
    issues: list[dict[str, Any]] = Field(default_factory=list)


class LedgerCreditCardPaymentOptionsReadResponse(BaseModel):
    model_config = ConfigDict(strict=True)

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
        return self


class LedgerSubscriptionObligationDetail(BaseModel):
    model_config = ConfigDict(strict=True)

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
    model_config = ConfigDict(strict=True)

    frequency: str
    source_status: str
    category_id: str | None = None
    category_name: str | None = None
    category_path: str | None = None
    tags: list[str] = Field(default_factory=list)
    auto_post: bool
    payment_number: int
    installments_total: int
    installments_paid: int
    remaining_payments: int
    total_amount: float | None = None
    original_amount: float | None = None
    fee_per_period: float | None = None
    source_transaction_id: str | None = None


class LedgerCardStatementObligationDetail(BaseModel):
    model_config = ConfigDict(strict=True)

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
    amount_kind: Literal["settlement_remaining_due"]


class _LedgerUpcomingPaymentBase(LedgerAccountIdentitySnapshot):
    model_config = ConfigDict(strict=True)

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
    model_config = ConfigDict(strict=True)

    entity_scope: str
    as_of: str
    horizon_start: str
    horizon_date: str
    timezone: str
    include_overdue: bool
    source_types: list[Literal["installment", "subscription", "card_statement"]]
    scope_fingerprint: str


class LedgerUpcomingPaymentSummary(BaseModel):
    model_config = ConfigDict(strict=True)

    source_type: str
    currency: str
    amount: float
    count: int


class LedgerObligationProjectionIssue(BaseModel):
    model_config = ConfigDict(strict=True)

    source_type: Literal["installment", "subscription", "card_statement"]
    source_id: str | None = None
    code: str
    reason: str


class LedgerObligationAvailability(BaseModel):
    model_config = ConfigDict(strict=True)

    state: Literal["available", "partial", "unavailable"]
    reason: str | None = None
    issues: list[LedgerObligationProjectionIssue] = Field(default_factory=list)


class LedgerUpcomingPaymentsReadResponse(BaseModel):
    model_config = ConfigDict(strict=True)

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
    summary: list[LedgerUpcomingPaymentSummary]


class LedgerPaymentOccurrenceItem(BaseModel):
    model_config = ConfigDict(strict=True)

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
    model_config = ConfigDict(strict=True)

    items: list[LedgerPaymentOccurrenceItem]
    count: int
    start_date: str
    end_date: str
    as_of: str
