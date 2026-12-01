"""Public query parameter types, independent of agent tools."""

from datetime import date
from decimal import Decimal
from typing import Annotated, ClassVar, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from vestry.temporal_types import PeriodComparisonMode


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    temporal_basis: ClassVar[str] = "current_state"


class Observation(Parameters):
    temporal_basis = "observation_date"

    as_of: date = Field(
        description=(
            "Inclusive ledger-local observation date; "
            "defaults to the fixed business date of this run."
        ),
    )


class RecordedObservation(Observation):
    known_at: AwareDatetime | None = Field(
        default=None,
        description=(
            "Inclusive recorded-time cutoff for revisions and observations. "
            "Omit to use the latest available records; as_of is the independent "
            "business-date cutoff."
        ),
    )


class PostedTransactions(RecordedObservation):
    pass


class TransactionDefaults(Observation):
    query: str = Field(min_length=1)
    amount: Decimal | None = None
    tags: list[str] | None = None
    transaction_type: Literal["expense", "income", "transfer"] | None = None


class TransactionSources(Parameters):
    transaction_ids: list[str] | None = None


class Subscriptions(Observation):
    temporal_basis = "current_contract_with_dated_projection"

    active_only: bool = True


class Installments(Parameters):
    temporal_basis = "current_contract_with_dated_projection"

    active_only: bool = False


class Categories(Parameters):
    include_archived: bool = False


class Payments(Observation):
    horizon_days: int = Field(default=7, gt=0)
    include_overdue: bool = True
    source_types: (
        list[Literal["subscription", "installment", "card_statement"]] | None
    ) = None


class SubscriptionOccurrences(Payments):
    source_types: tuple[Literal["subscription"]] = ("subscription",)


class InstallmentPayments(Payments):
    source_types: tuple[Literal["installment"]] = ("installment",)


class Budget(Observation):
    month: str = Field(
        default_factory=lambda data: data["as_of"].strftime("%Y-%m"),
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
        description="Budget month; defaults to the calendar month of as_of.",
    )


class SpendingForecast(Observation):
    temporal_basis = "dated_spending_projection"
    account_id: str | None = None


class BudgetHistory(Observation):
    temporal_basis = "historical_month_ends"

    months: int = Field(default=12, gt=0)


class Goals(Parameters):
    goal_ids: list[str] | None = None
    lifecycle_states: list[Literal["draft", "active", "paused", "archived"]] = Field(
        default_factory=lambda: ["active", "paused"]
    )


class GoalRules(Goals, RecordedObservation):
    """Definition time applies to rules; lifecycle filters the current registry."""

    temporal_basis = "historical_definition_with_current_lifecycle"


class GoalDefinitions(GoalRules):
    """Applicable definitions for the same current Goal universe as other views."""


class GoalHistory(Parameters):
    temporal_basis = "historical_period_end"

    goal_ids: list[str] = Field(min_length=1)
    factor_keys: list[str] | None = None
    start_date: date
    end_date: date
    include_partial: bool = True

    @model_validator(mode="after")
    def window(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date")
        return self


class Account(Observation):
    account_id: str | None = None


class Merchants(Observation):
    temporal_basis = "observation_window"

    start_date: date
    end_date: date | None = None
    account_ids: list[str] | None = None
    category_ids: list[str] | None = None
    currencies: list[str] | None = None
    cursor: str | None = None
    limit: int | None = Field(
        default=None, gt=0, description="Omit for every merchant."
    )


class Balance(Observation):
    include_breakdown: bool = True


class Positions(Balance):
    include_breakdown: Literal[True] = True


Period = Annotated[
    str,
    Field(
        pattern=(
            r"^(last_month|this_month|ytd|last_year|all_time|custom|"
            r"last_[1-9][0-9]*_(complete_)?months)$"
        ),
        description=(
            "Observation window: last_N_months includes the current partial month; "
            "last_N_complete_months ends at the prior month end. "
            "Explicit start_date/end_date define a custom inclusive window."
        ),
    ),
]


class Window(Observation):
    temporal_basis = "observation_window"

    period: Period = "last_month"
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def window(self):
        if self.start_date is not None or self.end_date is not None:
            if self.start_date is None or self.end_date is None:
                raise ValueError("start_date and end_date are required together")
            if not self.start_date <= self.end_date <= self.as_of:
                raise ValueError("Dates must satisfy start_date <= end_date <= as_of")
            self.period = "custom"
        elif self.period == "custom":
            raise ValueError("custom requires start_date and end_date")
        return self


class Health(Window):
    period: Period = "last_3_complete_months"


class Cashflow(Window):
    period: Period = "last_6_months"


class FlowTotal(Window):
    """One recorded total over the selected dates and financial filters."""

    categories: list[str] | None = None
    exclude_categories: list[str] | None = None
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    category_match: Literal["exact", "root"] = "exact"


class FlowCategories(FlowTotal):
    group_by: Literal["category"] = "category"
    sort_by: Literal["amount", "name"] = "amount"
    top_n: int = Field(default=0, ge=0, description="Zero returns every group.")
    category_view: Literal["root", "leaf", "full_path"] | None = None


class FlowTrend(FlowTotal):
    group_by: Literal["day", "week", "month"] = "month"


class ExpenseComparison(FlowCategories):
    compare_to: PeriodComparisonMode
    comparison_months: int = Field(
        default=3,
        gt=0,
        le=12,
        description=(
            "Baseline months for calendar_month comparison, not the query window."
        ),
    )
