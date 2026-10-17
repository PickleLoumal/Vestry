"""Pure helpers for credit-card statement cycles and payment amounts."""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    quantize_currency_amount,
    validate_currency_amount_precision,
)

Money = Decimal
PaymentMode = Literal["minimum", "full", "custom"]
PaymentClassification = Literal["under", "exact", "over"]
PaymentProgressKind = Literal["paid", "overpaid"]


@dataclass(frozen=True)
class CardCycle:
    cycle_start: date
    closing_date: date
    due_date: date


@dataclass(frozen=True)
class DraftStatement:
    cycle: CardCycle
    previous_balance: Money
    new_charges: Money
    payments_credits: Money
    statement_balance: Money
    minimum_payment_due: Money
    is_open: bool
    paid_amount: Money = Decimal("0.00")
    cash_payments: Money = Decimal("0.00")
    settlement_cash_payments: Money = Decimal("0.00")
    excluded_carry_amount: Money = Decimal("0.00")
    excluded_carry_settlement_amount: Money = Decimal("0.00")
    statement_credits: Money = Decimal("0.00")
    balance_correction_amount: Money = Decimal("0.00")
    charge_transaction_ids: tuple[str, ...] = ()
    credit_transaction_ids: tuple[str, ...] = ()
    correction_transaction_ids: tuple[str, ...] = ()
    activity_amounts: dict[str, Decimal] = field(default_factory=dict)
    daily_charges: tuple[Decimal, ...] | None = None
    daily_payments: tuple[Decimal, ...] | None = None
    daily_statement_balances: tuple[Decimal | None, ...] | None = None
    correction_activity_total: Decimal = Decimal("0")
    balance_basis_adjustment: Money = Decimal("0")
    ledger_difference: Money | None = Decimal("0")
    statement_id: str | None = None


def current_statement(
    drafts: list[DraftStatement], as_of: date
) -> DraftStatement | None:
    """The latest issued statement, or the first upcoming one before issuance.

    A new accrual window is not a new issued statement. Passing the payment due
    date must not silently advance the displayed statement to next month.
    """
    issued = [d for d in drafts if d.cycle.closing_date <= as_of]
    if issued:
        return max(issued, key=lambda d: d.cycle.closing_date)
    return next((d for d in drafts if d.is_open), None)


@dataclass(frozen=True)
class PaymentProgress:
    label: str
    kind: PaymentProgressKind
    paid_percent: int
    overpaid_percent: int | None = None


def _money(
    value: Decimal | float | int | str | None,
    *,
    currency: str,
) -> Decimal:
    if value is None:
        value = Decimal("0")
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return quantize_currency_amount(value, currency)


def _validated_money(
    value: Decimal | float | int | str,
    *,
    currency: str,
) -> Decimal:
    return validate_currency_amount_precision(Decimal(str(value)), currency)


def _month_with_delta(year: int, month: int, delta: int) -> tuple[int, int]:
    zero_based = year * 12 + (month - 1) + delta
    target_year, target_month = divmod(zero_based, 12)
    return target_year, target_month + 1


def _day_in_month(year: int, month: int, preferred_day: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(preferred_day, last_day))


def _next_closing_after(cycle_start: date, statement_day: int) -> date:
    """Return the first statement date strictly after ``cycle_start``.

    A changed statement day can make the first forward-effective cycle shorter
    or longer than a calendar month.  Keeping the supplied start boundary is
    what prevents the new schedule from reaching back into a preserved cycle.
    """
    closing_date = _day_in_month(
        cycle_start.year,
        cycle_start.month,
        statement_day,
    )
    if closing_date <= cycle_start:
        year, month = _month_with_delta(cycle_start.year, cycle_start.month, 1)
        closing_date = _day_in_month(year, month, statement_day)
    return closing_date


def compute_due_date(closing_date: date, payment_due_day: int) -> date:
    due_date = _day_in_month(closing_date.year, closing_date.month, payment_due_day)
    if due_date <= closing_date:
        due_year, due_month = _month_with_delta(due_date.year, due_date.month, 1)
        due_date = _day_in_month(due_year, due_month, payment_due_day)
    return due_date


def current_open_cycle(
    *,
    statement_day: int,
    payment_due_day: int,
    as_of: date | None = None,
) -> CardCycle:
    today = as_of or ledger_business_date()
    this_month_statement = _day_in_month(today.year, today.month, statement_day)
    if today < this_month_statement:
        closing_date = this_month_statement
    else:
        next_year, next_month = _month_with_delta(today.year, today.month, 1)
        closing_date = _day_in_month(next_year, next_month, statement_day)

    start_year, start_month = _month_with_delta(
        closing_date.year,
        closing_date.month,
        -1,
    )
    cycle_start = _day_in_month(start_year, start_month, statement_day)
    return CardCycle(
        cycle_start=cycle_start,
        closing_date=closing_date,
        due_date=compute_due_date(closing_date, payment_due_day),
    )


def enumerate_closed_cycles(
    *,
    statement_day: int,
    payment_due_day: int,
    first_cycle_start: date,
    as_of: date | None = None,
) -> list[CardCycle]:
    today = as_of or ledger_business_date()
    cycles: list[CardCycle] = []
    cycle_start = first_cycle_start

    while True:
        closing_date = _next_closing_after(cycle_start, statement_day)
        if closing_date > today:
            break
        cycles.append(
            CardCycle(
                cycle_start=cycle_start,
                closing_date=closing_date,
                due_date=compute_due_date(closing_date, payment_due_day),
            )
        )
        cycle_start = closing_date

    return cycles


def first_statement_cycle_start(
    created_on: date,
    statement_day: int | None,
) -> date:
    """First cycle_start for a card, derived from when the account began.

    Shared by the statement repository and the account summary so both paths
    enumerate the same cycle history (single source of truth).
    """
    day = statement_day if statement_day else created_on.day
    if created_on.day <= day:
        year, month = _month_with_delta(created_on.year, created_on.month, -1)
    else:
        year, month = created_on.year, created_on.month
    return _day_in_month(year, month, day)


def remaining_statement_due(
    *,
    statement_balance: Decimal,
    paid_amount: Decimal,
    currency: str,
) -> Decimal:
    return _money(
        max(
            _money(statement_balance, currency=currency)
            - _money(paid_amount, currency=currency),
            Decimal("0"),
        ),
        currency=currency,
    )


def resolve_payment_amount(
    *,
    mode: PaymentMode,
    custom_amount: Decimal | None,
    minimum_due: Decimal,
    statement_balance: Decimal,
    paid_amount: Decimal = Decimal("0.00"),
    currency: str,
    minimum_paid_amount: Decimal,
) -> Decimal:
    remaining_due = remaining_statement_due(
        statement_balance=statement_balance,
        paid_amount=paid_amount,
        currency=currency,
    )
    if mode == "minimum":
        minimum_remaining = max(
            _money(minimum_due, currency=currency)
            - max(
                _money(minimum_paid_amount, currency=currency),
                Decimal("0"),
            ),
            Decimal("0"),
        )
        return _money(
            min(minimum_remaining, remaining_due),
            currency=currency,
        )
    if mode == "full":
        return remaining_due
    if mode == "custom":
        if custom_amount is None:
            raise ValueError("custom_amount is required when mode='custom'")
        amount = _validated_money(custom_amount, currency=currency)
        if amount < 0:
            raise ValueError("custom_amount must be non-negative")
        return amount
    raise ValueError(f"Unsupported payment mode: {mode}")


def classify_payment(
    *,
    paid_amount: Decimal,
    statement_balance: Decimal,
    currency: str,
) -> PaymentClassification:
    paid = _money(paid_amount, currency=currency)
    balance = _money(statement_balance, currency=currency)
    if paid < balance:
        return "under"
    if paid > balance:
        return "over"
    return "exact"


def payment_progress(
    *,
    paid_amount: Decimal,
    statement_balance: Decimal,
    currency: str,
) -> PaymentProgress:
    paid = max(_money(paid_amount, currency=currency), Decimal("0"))
    balance = max(_money(statement_balance, currency=currency), Decimal("0"))
    if balance <= Decimal("0.00"):
        if paid > Decimal("0.00"):
            return PaymentProgress(
                label="Overpaid",
                kind="overpaid",
                paid_percent=100,
                overpaid_percent=None,
            )
        return PaymentProgress(label="0% paid", kind="paid", paid_percent=0)

    overpaid = paid - balance
    if overpaid > Decimal("0.00"):
        percent = (overpaid / balance * Decimal("100")).quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP,
        )
        return PaymentProgress(
            label=f"{percent}% overpaid",
            kind="overpaid",
            paid_percent=100,
            overpaid_percent=int(percent),
        )

    percent = (paid / balance * Decimal("100")).quantize(
        Decimal("1"),
        rounding=ROUND_HALF_UP,
    )
    return PaymentProgress(
        label=f"{percent}% paid",
        kind="paid",
        paid_percent=int(percent),
        overpaid_percent=0,
    )


def payment_progress_label(
    *,
    paid_amount: Decimal,
    statement_balance: Decimal,
    currency: str,
) -> str:
    return payment_progress(
        paid_amount=paid_amount,
        statement_balance=statement_balance,
        currency=currency,
    ).label


def statement_cycles(
    *,
    statement_day: int | None,
    payment_due_day: int | None,
    first_cycle_start: date,
    as_of: date,
    preserved_cycles: list[CardCycle] | None = None,
    schedule_anchor: CardCycle | None = None,
) -> list[CardCycle]:
    if schedule_anchor is not None:
        # Stored historical boundaries are immutable. Only this anchor and its
        # successors use the revised calendar, including the due-month offset.
        cycles = sorted(
            [
                c
                for c in (preserved_cycles or [])
                if c.closing_date <= schedule_anchor.cycle_start
            ],
            key=lambda c: c.closing_date,
        )
        cycle = schedule_anchor
        baseline = schedule_anchor
        offset = 0

        def advance(start: date) -> CardCycle:
            nonlocal offset
            offset += 1
            closing = _day_in_month(
                *_month_with_delta(
                    baseline.closing_date.year, baseline.closing_date.month, offset
                ),
                baseline.closing_date.day,
            )
            due = _day_in_month(
                *_month_with_delta(
                    baseline.due_date.year, baseline.due_date.month, offset
                ),
                baseline.due_date.day,
            )
            return CardCycle(start, closing, max(due, closing + timedelta(days=1)))

        for recorded in sorted(preserved_cycles or [], key=lambda c: c.closing_date):
            if recorded.closing_date <= schedule_anchor.cycle_start:
                continue
            while cycle.closing_date <= recorded.cycle_start:
                cycles.append(cycle)
                cycle = advance(cycle.closing_date)
            # Explicit bank dates remain authoritative even after an anchor was
            # configured. Never discard confirmed rows or their payment links.
            effective = CardCycle(
                cycle.cycle_start, recorded.closing_date, recorded.due_date
            )
            cycles.append(effective)
            if effective != cycle:
                baseline, offset = effective, 0
            cycle = advance(effective.closing_date)
        if cycles and cycles[-1].closing_date > as_of:
            return cycles
        while True:
            cycles.append(cycle)
            if cycle.closing_date > as_of:
                return cycles
            cycle = advance(cycle.closing_date)
    cycles = []
    start = first_cycle_start
    for recorded in sorted(preserved_cycles or [], key=lambda c: c.closing_date):
        cycles.append(CardCycle(start, recorded.closing_date, recorded.due_date))
        start = recorded.closing_date
    if statement_day is not None and payment_due_day is not None:
        start = cycles[-1].closing_date if cycles else first_cycle_start
        if not cycles or start <= as_of:
            closed = enumerate_closed_cycles(
                statement_day=statement_day,
                payment_due_day=payment_due_day,
                first_cycle_start=start,
                as_of=as_of,
            )
            cycles.extend(closed)
            start = closed[-1].closing_date if closed else start
            closing = _next_closing_after(start, statement_day)
            cycles.append(
                CardCycle(start, closing, compute_due_date(closing, payment_due_day))
            )
    return cycles


def build_statement_drafts(
    *,
    statement_day: int | None,
    payment_due_day: int | None,
    opening_owed: Decimal,
    as_of: date,
    flows: list[dict[str, Any]],
    first_cycle_start: date,
    confirmed_balances_by_closing_date: dict[date, Decimal] | None = None,
    confirmed_minimums_by_closing_date: dict[date, Decimal] | None = None,
    preserved_cycles: list[CardCycle] | None = None,
    schedule_anchor: CardCycle | None = None,
    carry_forward_disabled_closing_dates: set[date] | None = None,
    ledger_balances_by_date: dict[date, Decimal | None],
    currency: str,
) -> list[DraftStatement]:
    """Build closing snapshots and subsequent cash settlement from posting dates.

    A closing snapshot already includes every payment through its closing date.
    Target links identify the recorded action; they cannot move its cash date.
    Reminder controls never enter the balance equation.
    """
    cycles = statement_cycles(
        statement_day=statement_day,
        payment_due_day=payment_due_day,
        first_cycle_start=first_cycle_start,
        as_of=as_of,
        preserved_cycles=preserved_cycles,
        schedule_anchor=schedule_anchor,
    )

    confirmed = confirmed_balances_by_closing_date or {}
    minimums = confirmed_minimums_by_closing_date or {}
    activities: list[list[dict[str, Any]]] = [[] for _ in cycles]
    # Display ownership follows an explicit payment binding. Accounting activity
    # and settlement retain the real posting date, independently of this list.
    display_credits: list[list[dict[str, Any]]] = [[] for _ in cycles]
    cycle_index_by_closing = {cycle.closing_date: i for i, cycle in enumerate(cycles)}
    settlement_events: list[tuple[date, Decimal, bool, date | None, bool]] = []
    for flow in flows:
        day = flow.get("date")
        if day is None or day > as_of:
            continue
        if str(flow.get("card_currency") or "").upper() != currency.upper():
            raise ValueError(
                "Credit-card statement flow currency must match the card account"
            )
        amount = _money(flow.get("card_amount_signed"), currency=currency)
        kind = str(flow.get("entry_kind") or "").lower()
        cash = (
            amount > 0
            and kind in {"transfer", "fx_exchange", "credit_card_payment"}
            and str(flow.get("source_type") or "").lower() != "installment"
        )
        item = {
            **flow,
            "amount": amount,
            "cash": cash,
            "correction": (
                kind == "reconciliation"
                or flow.get("record_kind") == "balance_adjustment"
            ),
        }
        if amount > 0:
            settlement_events.append(
                (
                    day,
                    amount,
                    cash,
                    flow.get("settlement_closing_date")
                    if item["correction"]
                    else flow.get("payment_closing_date"),
                    item["correction"],
                )
            )
        index = next(
            (
                i
                for i, cycle in enumerate(cycles)
                if cycle.cycle_start <= day <= cycle.closing_date
            ),
            None,
        )
        if index is not None:
            activities[index].append(item)
        if amount > 0 and not item["correction"]:
            display_index = (
                cycle_index_by_closing.get(flow.get("payment_closing_date"), index)
                if cash
                else index
            )
            if display_index is not None:
                display_credits[display_index].append(item)

    # Dates are the available precision. Cash precedes non-cash credits on the
    # same date, so minimum-payment allocation is stable and conservative.
    settlement_events.sort(key=lambda event: (event[0], not event[2]))
    disabled_closings = carry_forward_disabled_closing_dates or set()

    def separate_target(closing: date, target: date | None) -> bool:
        if target is None or target <= closing:
            return False
        # A later confirmed bank bill reunites the account debt. Otherwise an
        # intervening reset separates the target from all older snapshots.
        confirmed_anchor = max(
            (day for day in confirmed if closing < day <= target),
            default=closing,
        )
        return any(
            max(closing, confirmed_anchor) <= day < target for day in disabled_closings
        )

    def settlement_after(closing: date, *, cash_only: bool = False) -> Decimal:
        # Explicit payments to a separate, later bill cannot settle excluded
        # debt as well. Otherwise retain the posting-date settlement contract.
        return sum(
            (
                amount
                for day, amount, cash, target, correction in settlement_events
                if day > closing
                and (not cash_only or cash)
                and (not correction or target == closing)
                and not separate_target(closing, target)
            ),
            Decimal(0),
        )

    allocations_by_boundary: dict[tuple[date, Decimal] | None, list[Decimal]] = {}

    def excluded_allocations(boundary: tuple[date, Decimal] | None) -> list[Decimal]:
        """Allocate each posted credit once within the excluded segment.

        Explicit newer-bill payments bypass old carry; unbound credits use FIFO.
        Credit carry stays signed: later spending does not settle a debit.
        """
        if boundary not in allocations_by_boundary:
            residual = max(Decimal(0), boundary[1]) if boundary else Decimal(0)
            allocations = []
            for day, amount, _, target, correction in settlement_events:
                allocated = Decimal(0)
                if (
                    boundary
                    and day > boundary[0]
                    and not separate_target(boundary[0], target)
                    and (not correction or target == boundary[0])
                ):
                    allocated = min(residual, amount)
                    residual -= allocated
                allocations.append(allocated)
            allocations_by_boundary[boundary] = allocations
        return allocations_by_boundary[boundary]

    def excluded_at(boundary: tuple[date, Decimal] | None, day: date) -> Decimal:
        if boundary is None:
            return Decimal(0)
        return boundary[1] - sum(
            (
                allocated
                for event, allocated in zip(
                    settlement_events, excluded_allocations(boundary), strict=True
                )
                if event[0] <= day
            ),
            Decimal(0),
        )

    drafts: list[DraftStatement] = []
    carried = _money(opening_owed, currency=currency)
    carry_boundary: tuple[date, Decimal] | None = None
    issuer_difference = Decimal(0)
    for cycle, items, visible_credits in zip(
        cycles, activities, display_credits, strict=True
    ):
        charges = -sum(
            (f["amount"] for f in items if f["amount"] < 0 and not f["correction"]),
            Decimal(0),
        )
        daily_charges = [Decimal(0)] * max(
            0, (min(cycle.closing_date, as_of) - cycle.cycle_start).days + 1
        )
        for item in items:
            if item["amount"] < 0 and not item["correction"]:
                daily_charges[(item["date"] - cycle.cycle_start).days] -= item["amount"]
        cash = sum((f["amount"] for f in items if f["cash"]), Decimal(0))
        credits = sum(
            (
                f["amount"]
                for f in items
                if f["amount"] > 0 and not f["cash"] and not f["correction"]
            ),
            Decimal(0),
        )
        corrections = sum((f["amount"] for f in items if f["correction"]), Decimal(0))
        # Bank-confirmed amounts override the derived segment and establish a
        # new authoritative anchor. Controls never rewrite an issuer statement.
        if cycle.closing_date in confirmed:
            carry_boundary = None
        excluded_start = excluded_at(
            carry_boundary, cycle.cycle_start - timedelta(days=1)
        )
        excluded = excluded_at(carry_boundary, min(cycle.closing_date, as_of))
        previous_balance = carried - excluded_start
        balance = _money(
            previous_balance
            + charges
            - cash
            - credits
            - corrections
            + excluded_start
            - excluded,
            currency=currency,
        )
        ledger_balance = ledger_balances_by_date[min(cycle.closing_date, as_of)]
        ledger_owed = -ledger_balance if ledger_balance is not None else Decimal(0)
        authoritative_balance = _money(
            ledger_owed + issuer_difference - excluded, currency=currency
        )
        balance_basis_adjustment = balance - authoritative_balance
        balance = authoritative_balance
        # Read the same canonical posting basis as the closing snapshot. Do not
        # reconstruct debt from gross charges: opening snapshots, corrections,
        # refunds and prior issuer confirmations also affect the balance.
        balance_dates = [
            cycle.cycle_start + timedelta(days=i) for i in range(len(daily_charges))
        ]
        daily_statement_balances = (
            [
                _money(
                    -ledger_balances_by_date[day]
                    + issuer_difference
                    - excluded_at(carry_boundary, day),
                    currency=currency,
                )
                if ledger_balances_by_date[day] is not None
                else None
                for day in balance_dates
            ]
            if balance_dates
            and all(day in ledger_balances_by_date for day in balance_dates)
            else None
        )
        if cycle.closing_date in confirmed:
            balance = _money(confirmed[cycle.closing_date], currency=currency)
            # A bank statement before ledger coverage cannot be compared with zero.
            # The later opening snapshot already establishes the account position.
            issuer_difference = (
                balance - ledger_owed if ledger_balance is not None else Decimal(0)
            )
            if daily_statement_balances and cycle.closing_date <= as_of:
                daily_statement_balances[-1] = balance
        billed = balance
        # Excluded debt settled after this snapshot must not also pay the new
        # segment. Use the same dated allocation for cash/minimum and total due.
        excluded_settled = Decimal(0)
        excluded_cash = Decimal(0)
        payment_end = min(cycle.due_date, as_of)
        daily_payments = [Decimal(0)] * max(
            0, (payment_end - cycle.cycle_start).days + 1
        )
        for event, allocated in zip(
            settlement_events, excluded_allocations(carry_boundary), strict=True
        ):
            day, amount, cash_event, target, correction = event
            if day > cycle.closing_date:
                if cash_event:
                    excluded_cash += allocated
                if not correction or target == cycle.closing_date:
                    excluded_settled += allocated
            if (
                cash_event
                and cycle.cycle_start <= day <= payment_end
                # Chart ownership follows the explicit bill binding, just like
                # display_credits. Overlapping grace windows must not repeat a
                # prior bill's payment on a newer bill's Payment curve. This
                # does not change posting-date balances or settlement above.
                and (target is None or target == cycle.closing_date)
                and not separate_target(cycle.closing_date, target)
            ):
                daily_payments[(day - cycle.cycle_start).days] += amount - allocated
        settled_cash = _money(
            max(
                Decimal(0),
                settlement_after(cycle.closing_date, cash_only=True) - excluded_cash,
            ),
            currency=currency,
        )
        paid = _money(
            min(
                max(billed, Decimal(0)),
                max(
                    Decimal(0), settlement_after(cycle.closing_date) - excluded_settled
                ),
            ),
            currency=currency,
        )
        drafts.append(
            DraftStatement(
                cycle=cycle,
                previous_balance=_money(previous_balance, currency=currency),
                new_charges=_money(charges, currency=currency),
                payments_credits=_money(cash + credits, currency=currency),
                statement_balance=billed,
                minimum_payment_due=min(
                    max(billed, Decimal(0)),
                    minimums.get(cycle.closing_date, _money(0, currency=currency)),
                ),
                is_open=cycle.closing_date > as_of,
                paid_amount=paid,
                cash_payments=_money(cash, currency=currency),
                settlement_cash_payments=settled_cash,
                excluded_carry_amount=_money(excluded, currency=currency),
                excluded_carry_settlement_amount=_money(
                    excluded_start - excluded, currency=currency
                ),
                statement_credits=_money(credits, currency=currency),
                balance_correction_amount=_money(
                    corrections,
                    currency=currency,
                ),
                charge_transaction_ids=tuple(
                    str(f["transaction_id"])
                    for f in items
                    if f.get("transaction_id")
                    and f["amount"] < 0
                    and not f["correction"]
                ),
                credit_transaction_ids=tuple(
                    str(f["transaction_id"])
                    for f in visible_credits
                    if f.get("transaction_id")
                ),
                correction_transaction_ids=tuple(
                    str(f["transaction_id"])
                    for f in items
                    if f.get("transaction_id") and f["correction"]
                ),
                activity_amounts={
                    str(f["transaction_id"]): f["amount"]
                    for f in [
                        *(f for f in items if f["amount"] <= 0 or f["correction"]),
                        *visible_credits,
                    ]
                    if f.get("transaction_id")
                },
                daily_charges=tuple(daily_charges),
                daily_payments=tuple(daily_payments),
                daily_statement_balances=(
                    tuple(daily_statement_balances)
                    if daily_statement_balances is not None
                    else None
                ),
                correction_activity_total=_money(corrections, currency=currency),
                balance_basis_adjustment=_money(
                    balance_basis_adjustment, currency=currency
                ),
                ledger_difference=(
                    _money(issuer_difference, currency=currency)
                    if ledger_balance is not None
                    else None
                ),
            )
        )
        carried = balance + excluded
        if cycle.closing_date in disabled_closings:
            carry_boundary = (cycle.closing_date, carried)
    return drafts
