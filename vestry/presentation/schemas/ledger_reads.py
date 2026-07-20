"""Response schemas for read-only ledger assistant tools."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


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


class LedgerRecentSpendingItem(BaseModel):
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


class LedgerAccountRepaymentSummary(BaseModel):
    model_config = ConfigDict(strict=True)

    account_id: str
    account_name: str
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
    subtype: str | None = None
    currency_code: str
    current_balance: float
    current_balance_reporting: float | None = None
    reporting_currency: str | None = None
    account_role: str | None = None
    include_net_worth: bool
    notes: str | None = None
    card_network: str = "generic"
    card_last4: str | None = None
    credit_card: dict[str, Any] | None = None
    last_activity_date: str | None = None
    repayment_summary: LedgerAccountRepaymentSummary | None = None


class LedgerAccountsReadResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    accounts: list[LedgerAccountReadItem]
    count: int
    credit_card_repayment_summaries: list[LedgerAccountRepaymentSummary]


class LedgerSubscriptionDuplicateGroup(BaseModel):
    model_config = ConfigDict(strict=False)

    group_id: str
    reason: str
    subscriptions: list[dict[str, Any]]


class LedgerSubscriptionsReadResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    subscriptions: list[dict[str, Any]]
    count: int
    active_only: bool
    duplicate_groups: list[LedgerSubscriptionDuplicateGroup]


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


class LedgerCardStatementPreviewItem(BaseModel):
    model_config = ConfigDict(strict=True)

    account_id: str
    account_name: str
    currency: str
    forecast: LedgerCardStatementForecast
    pending_statement: LedgerPendingCardStatement | None = None


class LedgerCardStatementReadResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    cards: list[LedgerCardStatementPreviewItem]
    count: int


class LedgerUpcomingPaymentItem(BaseModel):
    model_config = ConfigDict(strict=True)

    source_type: Literal["installment", "subscription", "card_statement"]
    source_id: str
    name: str
    amount: float
    currency: str
    due_date: str
    account_id: str
    status: str


class LedgerUpcomingPaymentSummary(BaseModel):
    model_config = ConfigDict(strict=True)

    source_type: str
    currency: str
    amount: float
    count: int


class LedgerUpcomingPaymentsReadResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    obligations: list[LedgerUpcomingPaymentItem]
    count: int
    horizon_days: int
    include_overdue: bool
    as_of: str
    horizon_date: str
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
