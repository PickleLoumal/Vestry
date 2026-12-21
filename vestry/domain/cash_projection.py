"""One dated stream, with independent recognition, liquidity and budget effects.

The observation date is closed. Balances already include its settlements and
period net already includes its postings. Future dates are ledger-local dates.
"""

from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, localcontext
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.ledger.currencies import normalize_currency_code

type Amount = Annotated[Decimal, Field(allow_inf_nan=False, max_digits=38)]
type Magnitude = Annotated[Amount, Field(ge=0)]
type Name = Annotated[str, Field(pattern=r"^[^\W\d]\w*$", max_length=100)]
type EventKind = Literal[
    "income", "expense", "principal", "transfer_in", "transfer_out", "transfer"
]
ZERO = Decimal(0)
DAY = timedelta(days=1)
VERSION = "cash-projection-v1"


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CashEvent(Record):
    occurrence_key: str = Field(min_length=1)
    kind: EventKind
    amount: Magnitude
    posting_date: date
    cash_date: date | None
    source: str
    source_id: str
    account_id: str | None = None
    posted: bool = False
    exclude_from_ei: bool = False
    exclude_from_budget: bool = False
    cash_excluded: bool = False
    cash_amount: Magnitude | None = None

    @property
    def net_effect(self):
        if self.exclude_from_ei:
            return ZERO
        return {"income": self.amount, "expense": -self.amount}.get(self.kind, ZERO)

    @property
    def cash_effect(self):
        if self.cash_excluded or self.kind == "transfer":
            return ZERO
        amount = self.amount if self.cash_amount is None else self.cash_amount
        return amount if self.kind in ("income", "transfer_in") else -amount


class ProjectionBasis(Record):
    currency: str
    opening_cash: Amount | None
    realized_net: Amount | None
    events: tuple[CashEvent, ...] = ()
    query_scope: dict
    issues: tuple[str, ...] = ()
    cash_issues: tuple[str, ...] = ()


class Opening(Record):
    """A hypothetical basis independent of ledger positions and schedules."""

    opening_cash: Amount = Field(description="Spendable balance at close of as_of.")
    realized_net: Amount = Field(
        description="Included income less expenses from start_date through as_of."
    )


class PlannedEvent(Record):
    """One additional occurrence. Split principal and interest into distinct events."""

    name: Name
    kind: EventKind
    amount: Magnitude
    posting_date: date
    cash_date: date | None = Field(
        description="Settlement date, or null when unknown. May be after end_date."
    )
    exclude_from_ei: bool = False
    exclude_from_budget: bool = False

    def event(self):
        return CashEvent(
            **self.model_dump(exclude={"name"}),
            occurrence_key=self.name,
            source="assumption",
            source_id=self.name,
        )


class DailyBudget(Record):
    """An undated base or one inclusive replacement window, pooled by name."""

    name: Name
    rate: Magnitude
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def paired_dates(self):
        if (self.start_date is None) != (self.end_date is None):
            raise ValueError("Specify both budget dates, or neither for the base rate")
        return self


class Settlement(Record):
    """Explicit settlement for an outstanding event. Does not change its posting."""

    occurrence_key: str = Field(min_length=1)
    cash_date: date


class PaymentTest(Record):
    """A one-off debit against the unmodified path. No booking is created."""

    payment_date: date
    excess: Amount | None = Field(
        default=None,
        gt=0,
        description=(
            "Additional amount above the maximum, strictly positive. "
            "Omit for capacity alone. Supply the requested increment for a stress test."
        ),
    )


def _month_end(day: date) -> date:
    return day.replace(day=monthrange(day.year, day.month)[1])


class Projection(Record):
    """The as_of calendar month by default. Custom periods include both endpoints."""

    as_of: date = Field(
        description="Last actual close. Forecast spending starts the next day."
    )
    start_date: date = Field(
        default_factory=lambda data: data["as_of"].replace(day=1),
        description="Custom first day. Omit for the month containing as_of.",
    )
    end_date: date = Field(
        default_factory=lambda data: _month_end(data["as_of"]),
        description="Custom last included day. Omit for month-end.",
    )
    currency: str
    opening: Opening | None = Field(
        default=None,
        description=(
            "Omit for ledger balances, period net and obligations. Supplying both "
            "opening amounts selects a standalone hypothetical scenario."
        ),
    )
    reserve: Magnitude = ZERO
    payment_test: PaymentTest | None = None
    events: tuple[PlannedEvent, ...] = ()
    settlements: tuple[Settlement, ...] = ()
    daily: tuple[DailyBudget, ...] = Field(
        default=(),
        description=(
            "One undated base plus dated overrides. "
            "Give each rate and event a distinct name."
        ),
    )
    included: tuple[str, ...] = Field(
        default=(),
        description=(
            "Expense occurrence keys already inside the rate on their posting date. "
            "Use planned event names or ledger occurrence keys."
        ),
    )
    additional: tuple[str, ...] = Field(
        default=(),
        description=(
            "Expense occurrence keys outside daily rates. With daily rates classify "
            "every budget-eligible expense exactly once."
        ),
    )

    _currency = field_validator("currency")(normalize_currency_code)

    @model_validator(mode="after")
    def timeline(self):
        if ("start_date" in self.model_fields_set) != (
            "end_date" in self.model_fields_set
        ):
            raise ValueError(
                "Supply both inclusive dates, or omit both for the calendar month."
            )
        if not self.start_date <= self.as_of < self.end_date:
            raise ValueError("Expected start_date <= as_of < end_date")
        if self.opening is None and (self.end_date - self.as_of).days > 365:
            raise ValueError("Ledger projections cover at most 365 future closes")
        if (self.end_date - self.as_of).days > 3660:
            raise ValueError("Project at most 3660 daily closes per request")
        if self.payment_test and not (
            self.as_of < self.payment_test.payment_date <= self.end_date
        ):
            raise ValueError("Payment test date must be inside the future window")
        names = ["reserve", *(item.name for item in (*self.daily, *self.events))]
        if len(names) != len(set(names)):
            raise ValueError(
                "Give each rate and event a unique name. Use one undated base "
                "and a differently named replacement rate. reserve is reserved."
            )
        keys = (*self.included, *self.additional)
        if len(set(keys)) != len(keys):
            raise ValueError("An occurrence can have only one budget membership")
        if len({s.occurrence_key for s in self.settlements}) != len(self.settlements):
            raise ValueError("Duplicate settlement for one occurrence")
        if any(s.cash_date <= self.as_of for s in self.settlements):
            raise ValueError("Use a future settlement date")
        for event in self.events:
            if not self.as_of < event.posting_date <= self.end_date:
                raise ValueError(f"{event.name}: posting outside future dates")
            if event.cash_date is not None and event.cash_date <= self.as_of:
                raise ValueError(f"{event.name}: settlement already in opening balance")
        self.calendar()
        return self

    def calendar(self):
        """Partition once. Replacement windows displace their base even at zero."""
        base = None
        slots = {}
        for rate in self.daily:
            if rate.start_date is None:
                if base is not None:
                    raise ValueError("Only one undated base daily rate is allowed")
                base = rate
                continue
            if not self.as_of < rate.start_date <= rate.end_date <= self.end_date:
                raise ValueError(f"{rate.name}: budget outside future dates")
            for day in _dates(rate.start_date, rate.end_date):
                if day in slots:
                    raise ValueError(f"Overlapping replacement rates on {day}")
                slots[day] = rate
        days = {
            day: slots.get(day, base) for day in _dates(self.as_of + DAY, self.end_date)
        }
        if self.daily and None in days.values():
            raise ValueError(
                "Daily budgets must cover every future date, use a zero rate for gaps"
            )
        return days

    def revise(self, revision):
        """Revise assumptions while retaining the captured positions and postings."""
        fields = {"reserve": (self.currency, self.reserve)}
        fields.update((b.name, (self.currency + "/day", b.rate)) for b in self.daily)
        fields.update((e.name, (self.currency, e.amount)) for e in self.events)
        updates = {}
        for change in revision.changes:
            if change.name not in fields:
                raise ValueError(f"Unknown projection assumption {change.name!r}")
            unit, old = fields[change.name]
            if change.unit != unit:
                raise ValueError(f"{change.name} requires {unit}")
            if old == change.value:
                raise ValueError(
                    f"{change.name} already has that value in the selected version"
                )
            updates[change.name] = change.value
        data = self.model_dump()
        if revision.payment_test:
            if self.payment_test == revision.payment_test:
                raise ValueError("The selected payment test is already current")
            data["payment_test"] = revision.payment_test.model_dump()
        data["reserve"] = updates.get("reserve", self.reserve)
        for group, key in (("daily", "rate"), ("events", "amount")):
            for row in data[group]:
                if row["name"] in updates:
                    row[key] = updates[row["name"]]
        settlements = {s.occurrence_key: s for s in self.settlements}
        settlements.update((s.occurrence_key, s) for s in revision.settlements)
        data["settlements"] = tuple(settlements.values())
        data["daily"] += tuple(rate.model_dump() for rate in revision.daily)
        data["events"] += tuple(event.model_dump() for event in revision.add_events)
        reassigned = set(revision.included + revision.additional)
        for group in ("included", "additional"):
            chosen = getattr(revision, group)
            if set(chosen).intersection(data[group]):
                raise ValueError(f"Expense already classified as {group}")
            data[group] = tuple(
                key for key in data[group] if key not in reassigned
            ) + tuple(chosen)
        return Projection.model_validate(data)


def _dates(first, last):
    for i in range((last - first).days + 1):
        yield first + i * DAY


def _occurrences(events):
    """Only a recorded binding can supersede a forecast. Never match by amount."""
    versions = {}
    for event in events:
        slot = (event.occurrence_key, event.posted)
        if versions.setdefault(slot, event) != event:
            raise ValueError(
                f"Conflicting records for occurrence {event.occurrence_key}"
            )
    return sorted(
        (
            event
            for (key, posted), event in versions.items()
            if posted or (key, True) not in versions
        ),
        key=lambda e: (e.posting_date, e.occurrence_key),
    )


def _residuals(plan, calendar, events):
    """Keep real payments dated. Spend only the remainder of each rate pool.

    Obligations displace discretionary spend on their own day first. Excess
    displaces later then earlier discretionary spend in the same pool. Debt
    charges retain their own settlement date even when included in a budget.
    """
    eligible = {
        e.occurrence_key: e
        for e in events
        if plan.daily
        and e.kind == "expense"
        and not e.exclude_from_budget
        and plan.as_of < e.posting_date <= plan.end_date
    }
    classified = set(plan.included) | set(plan.additional)
    if classified != eligible.keys():
        missing = eligible.keys() - classified
        extra = classified - eligible.keys()
        raise ValueError(
            "Only eligible expense occurrences belong in included or additional. "
            f"Missing: {sorted(missing)}. Remove: {sorted(extra)}."
        )
    committed = defaultdict(Decimal)
    for key in plan.included:
        event = eligible[key]
        committed[event.posting_date] += event.amount
    pools = defaultdict(list)
    residual = {}
    for day, rate in calendar.items():
        if rate is None:
            continue
        pools[rate.name].append(day)
        residual[day] = rate.rate - committed[day]
    for days in pools.values():
        excess = ZERO
        for day in days:
            left = residual[day] - excess
            residual[day] = max(ZERO, left)
            excess = max(ZERO, -left)
        for day in reversed(days):
            if not excess:
                break
            offset = min(excess, residual[day])
            excess -= offset
            residual[day] -= offset
    return residual


def _money(measure, label, zh):
    return Field(
        json_schema_extra={
            "currency_field": "currency",
            "measure": measure,
            "label": label,
            "labels": {"zh": zh},
        }
    )


def _date_field(label, zh):
    return Field(json_schema_extra={"label": label, "labels": {"zh": zh}})


class ProjectionSummary(Record):
    currency: str
    opening_cash: Decimal | None = _money(
        "liquid_balance", "Cash at observation close", "观察日收盘可用现金"
    )
    realized_net: Decimal | None = _money(
        "recognized_flow", "Realized surplus", "截至观察日净收支"
    )
    ending_surplus: Decimal | None = _money(
        "recognized_flow", "Period surplus", "期末结余"
    )
    ending_cash: Decimal | None = _money("liquid_balance", "Closing cash", "期末现金")
    minimum_cash: Decimal | None = _money(
        "liquid_balance", "Lowest future closing cash", "预测期最低日末现金"
    )
    minimum_date: date | None = _date_field("Date of lowest close", "最低日末现金日期")
    reserve: Decimal = _money("liquid_balance", "Required reserve", "最低现金要求")
    first_shortfall: date | None = _date_field(
        "First close below reserve", "首次低于储备的日期"
    )
    payment_capacity: Decimal | None = _money(
        "liquid_movement", "Maximum extra payment", "可追加支付上限"
    )
    binding_date: date | None = _date_field("Limiting close", "限制付款的最早日期")
    minimum_at_capacity: Decimal | None = _money(
        "liquid_balance", "Lowest close at maximum payment", "按上限支付后最低日末现金"
    )
    tested_payment: Decimal | None = _money(
        "liquid_movement", "Test payment", "试算支付额"
    )
    tested_minimum: Decimal | None = _money(
        "liquid_balance", "Lowest close after test payment", "试算后最低日末现金"
    )
    tested_shortfall: date | None = _date_field(
        "First close below reserve after test", "试算后首次低于储备的日期"
    )
    reserve_headroom: Decimal | None = _money(
        "liquid_balance", "Minimum reserve headroom", "最低现金余量"
    )
    issues: tuple[str, ...]


class ProjectionDay(Record):
    date: date
    currency: str
    budget: str | None
    allocated: Decimal = _money("cash_flow_amount", "Daily allocation", "当日预算")
    uncommitted_spend: Decimal = _money(
        "cash_flow_amount", "Discretionary spend", "预算内其余开支"
    )
    net_change: Decimal | None = _money(
        "recognized_flow", "Net income less expenses", "净收支"
    )
    cash_change: Decimal | None = _money("liquid_movement", "Cash movement", "现金变动")
    surplus: Decimal | None = _money(
        "recognized_flow", "Cumulative surplus", "累计结余"
    )
    cash_balance: Decimal | None = _money("liquid_balance", "Closing cash", "日末现金")
    payment_capacity: Decimal | None = _money(
        "liquid_movement", "Maximum extra payment", "当日可追加支付上限"
    )
    binding_date: date | None = Field(
        description=(
            "Earliest closing date from this payment onward that sets its capacity."
        )
    )


class ProjectionEvent(CashEvent):
    currency: str
    amount: Magnitude = _money("cash_flow_amount", "Face amount", "发生金额")
    cash_amount: Magnitude | None = _money(
        "liquid_movement", "Settlement amount override", "指定结算额"
    )
    net_change: Decimal = _money("recognized_flow", "Included net impact", "计入收支")
    cash_change: Decimal | None = _money(
        "liquid_movement", "Cash movement in window", "期内现金变动"
    )
    included: bool


class ProjectionReport(Record):
    summary: ProjectionSummary
    days: tuple[ProjectionDay, ...]
    events: tuple[ProjectionEvent, ...]


def project(plan: Projection, basis: ProjectionBasis) -> ProjectionReport:
    with localcontext() as ctx:
        ctx.prec = 90
        return _project(plan, basis)


def _project(plan, basis):
    if basis.currency != plan.currency:
        raise ValueError(f"Projection requires the basis currency {basis.currency}")
    if plan.opening is not None and (
        basis.events
        or plan.opening.opening_cash != basis.opening_cash
        or plan.opening.realized_net != basis.realized_net
    ):
        raise ValueError("Hypothetical opening and ledger basis cannot be mixed")
    calendar = plan.calendar()
    for field in ("start_date", "as_of", "end_date"):
        if (
            field in basis.query_scope
            and basis.query_scope[field] != getattr(plan, field).isoformat()
        ):
            raise ValueError(f"Projection basis mismatch: {field}")
    if {e.name for e in plan.events} & {e.occurrence_key for e in basis.events}:
        raise ValueError(
            "A planned event cannot override an existing ledger occurrence"
        )
    events = _occurrences([*basis.events, *(entry.event() for entry in plan.events)])
    by_key = {e.occurrence_key: e for e in events}
    for timing in plan.settlements:
        key = timing.occurrence_key
        event = by_key.get(key)
        if (
            event is None
            or event.cash_excluded
            or event.kind == "transfer"
            or (event.posted and event.cash_date is not None)
        ):
            raise ValueError(f"Expected an outstanding occurrence: {key}")
        by_key[key] = event.model_copy(update={"cash_date": timing.cash_date})
    events = tuple(by_key.values())
    residual = _residuals(plan, calendar, events)
    included = set(plan.included)
    net = defaultdict(Decimal)
    cash = defaultdict(Decimal)
    issues = [*basis.issues, *basis.cash_issues]
    cash_known = basis.opening_cash is not None and not issues
    net_known = basis.realized_net is not None and not basis.issues
    if basis.opening_cash is None:
        issues.append("missing_opening_cash")
    if basis.realized_net is None:
        issues.append("missing_realized_net")
    details = []
    for event in events:
        if (
            event.cash_date is not None
            and event.cash_date < event.posting_date
            and event.kind != "principal"
        ):
            raise ValueError(f"Settlement before posting for {event.occurrence_key}")
        impact = event.net_effect if event.posting_date in calendar else ZERO
        net[event.posting_date] += impact
        movement = event.cash_effect
        if movement and event.cash_date is None:
            issues.append(f"unknown_settlement:{event.occurrence_key}")
            cash_known = False
            movement = None
        elif event.cash_date not in calendar:
            movement = ZERO
        else:
            cash[event.cash_date] += movement
        details.append(
            {
                **event.model_dump(),
                "currency": plan.currency,
                "net_change": impact,
                "cash_change": movement,
                "included": event.occurrence_key in included,
            }
        )

    balance = basis.opening_cash if cash_known else None
    surplus = basis.realized_net if net_known else None
    minimum = low_date = shortfall = None
    days = []
    for day, rate in calendar.items():
        spend = residual.get(day, ZERO)
        flow = net[day] - spend
        movement = cash[day] - spend
        if net_known:
            surplus += flow
        if cash_known:
            balance += movement
            if minimum is None or balance < minimum:
                minimum, low_date = balance, day
            if shortfall is None and balance < plan.reserve:
                shortfall = day
        days.append(
            {
                "date": day,
                "currency": plan.currency,
                "budget": rate.name if rate else None,
                "allocated": rate.rate if rate else ZERO,
                "uncommitted_spend": spend,
                "net_change": flow if net_known else None,
                "cash_change": movement if cash_known else None,
                "surplus": surplus,
                "cash_balance": balance,
            }
        )
    # A one-off debit on day t reduces every close from t onward by the
    # same amount. If any close already breaches the reserve, no nonnegative
    # extra payment can make the whole plan feasible (distinct from exactly 0).
    constraint = None
    for row in reversed(days):
        if cash_known and shortfall is None:
            candidate = (row["cash_balance"], row["date"])
            constraint = candidate if constraint is None else min(constraint, candidate)
        row["payment_capacity"] = constraint[0] - plan.reserve if constraint else None
        row["binding_date"] = constraint[1] if constraint else None
    capacity = binding = minimum_at_capacity = None
    payment = tested_minimum = tested_shortfall = None
    if test := plan.payment_test:
        candidate = days[(test.payment_date - plan.as_of).days - 1]
        capacity = candidate["payment_capacity"]
        binding = candidate["binding_date"]
        if capacity is not None:
            # The pre-payment prefix already satisfies the reserve. The
            # limiting suffix close reaches it exactly at capacity.
            minimum_at_capacity = plan.reserve
            if test.excess is not None:
                payment = capacity + test.excess
                tested_minimum = minimum_at_capacity - test.excess
                tested_shortfall = next(
                    row["date"]
                    for row in days
                    if row["date"] >= test.payment_date
                    and row["cash_balance"] - payment < plan.reserve
                )
    summary = {
        "payment_capacity": capacity,
        "binding_date": binding,
        "minimum_at_capacity": minimum_at_capacity,
        "tested_payment": payment,
        "tested_minimum": tested_minimum,
        "tested_shortfall": tested_shortfall,
        "currency": plan.currency,
        "opening_cash": basis.opening_cash,
        "realized_net": basis.realized_net,
        "ending_surplus": surplus,
        "ending_cash": balance,
        "minimum_cash": minimum,
        "minimum_date": low_date,
        "reserve": plan.reserve,
        "first_shortfall": shortfall,
        "reserve_headroom": minimum - plan.reserve if cash_known else None,
        "issues": issues,
    }
    return ProjectionReport(summary=summary, days=days, events=details)


# Stable coordinates within a versioned, immutable domain invocation. Ordered
# rows are addressed by their captured ordinal, independently of VQL views.
TABLES = {
    "summary": ProjectionSummary,
    "days": ProjectionDay,
    "events": ProjectionEvent,
}


def projection_unit(table, field):
    definition = TABLES[table].model_fields[field]
    if (definition.json_schema_extra or {}).get("currency_field"):
        return "currency"
    if definition.annotation in (date, date | None):
        return "date"
    return None


def projection_result(report, path):
    """Select a typed field by its original position, before any view sorting."""
    table, *indices, field = path.split(".")
    unit = projection_unit(table, field)
    if unit is None:
        raise ValueError("Expected a dated or monetary projection result")
    row = report[table]
    if isinstance(row, list):
        (index,) = indices
        if not index.isascii() or not index.isdecimal() or int(index) >= len(row):
            raise ValueError("Unknown projection result row")
        row = row[int(index)]
    elif indices:
        raise ValueError("Summary has no row index")
    return row[field], unit


def replay_projection(arguments):
    plan = Projection.model_validate(arguments["plan"])
    basis = ProjectionBasis.model_validate(arguments["basis"])
    if plan.currency != arguments["currency"]:
        raise ValueError("Inconsistent projection currency")
    return project(plan, basis).model_dump(mode="json")
