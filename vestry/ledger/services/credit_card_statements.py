"""Pure helpers for credit-card statement cycles and payment amounts."""

from __future__ import annotations

import calendar
from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

Money = Decimal
PaymentMode = Literal["minimum", "full", "custom"]
PaymentClassification = Literal["under", "exact", "over"]
PaymentProgressKind = Literal["paid", "overpaid"]

_CENT = Decimal("0.01")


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


@dataclass(frozen=True)
class PaymentProgress:
    label: str
    kind: PaymentProgressKind
    paid_percent: int
    overpaid_percent: int | None = None


def _q2(value: Decimal | float | int | str | None) -> Decimal:
    if value is None:
        return Decimal("0.00")
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _month_with_delta(year: int, month: int, delta: int) -> tuple[int, int]:
    zero_based = year * 12 + (month - 1) + delta
    target_year, target_month = divmod(zero_based, 12)
    return target_year, target_month + 1


def _day_in_month(year: int, month: int, preferred_day: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(preferred_day, last_day))


def compute_due_date(closing_date: date, payment_due_day: int) -> date:
    due_date = _day_in_month(closing_date.year, closing_date.month, payment_due_day)
    if due_date < closing_date:
        due_year, due_month = _month_with_delta(
            closing_date.year, closing_date.month, 1
        )
        due_date = _day_in_month(due_year, due_month, payment_due_day)
    return due_date


def current_open_cycle(
    *,
    statement_day: int,
    payment_due_day: int,
    as_of: date | None = None,
) -> CardCycle:
    today = as_of or date.today()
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
    today = as_of or date.today()
    cycles: list[CardCycle] = []
    cycle_start = first_cycle_start

    while True:
        next_year, next_month = _month_with_delta(
            cycle_start.year,
            cycle_start.month,
            1,
        )
        closing_date = _day_in_month(next_year, next_month, statement_day)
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


def compute_minimum_payment(
    statement_balance: Decimal,
    minimum_payment_fixed_amount: Decimal | None,
    minimum_payment_rule: str | None = None,
) -> Decimal:
    balance = max(_q2(statement_balance), Decimal("0.00"))
    if minimum_payment_rule == "fixed_amount":
        fixed = max(_q2(minimum_payment_fixed_amount), Decimal("0.00"))
        return min(balance, fixed).quantize(_CENT, rounding=ROUND_HALF_UP)
    # issuer_default or unset (None) => pay the full remaining balance.
    return balance.quantize(_CENT, rounding=ROUND_HALF_UP)


def remaining_statement_due(
    *,
    statement_balance: Decimal,
    paid_amount: Decimal,
) -> Decimal:
    return max(_q2(statement_balance) - _q2(paid_amount), Decimal("0.00")).quantize(
        _CENT,
        rounding=ROUND_HALF_UP,
    )


def resolve_payment_amount(
    *,
    mode: PaymentMode,
    custom_amount: Decimal | None,
    minimum_due: Decimal,
    statement_balance: Decimal,
    paid_amount: Decimal = Decimal("0.00"),
) -> Decimal:
    remaining_due = remaining_statement_due(
        statement_balance=statement_balance,
        paid_amount=paid_amount,
    )
    if mode == "minimum":
        return min(_q2(minimum_due), remaining_due).quantize(
            _CENT, rounding=ROUND_HALF_UP
        )
    if mode == "full":
        return remaining_due
    if mode == "custom":
        if custom_amount is None:
            raise ValueError("custom_amount is required when mode='custom'")
        amount = _q2(custom_amount)
        if amount < 0:
            raise ValueError("custom_amount must be non-negative")
        return amount
    raise ValueError(f"Unsupported payment mode: {mode}")


def classify_payment(
    *,
    paid_amount: Decimal,
    statement_balance: Decimal,
) -> PaymentClassification:
    paid = _q2(paid_amount)
    balance = _q2(statement_balance)
    if paid < balance:
        return "under"
    if paid > balance:
        return "over"
    return "exact"


def payment_progress(
    *,
    paid_amount: Decimal,
    statement_balance: Decimal,
) -> PaymentProgress:
    paid = max(_q2(paid_amount), Decimal("0.00"))
    balance = max(_q2(statement_balance), Decimal("0.00"))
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
) -> str:
    return payment_progress(
        paid_amount=paid_amount,
        statement_balance=statement_balance,
    ).label


def build_statement_drafts(
    *,
    statement_day: int,
    payment_due_day: int,
    opening_owed: Decimal,
    minimum_payment_fixed_amount: Decimal | None,
    as_of: date,
    flows: list[dict[str, Any]],
    account_id: Any,
    first_cycle_start: date,
    minimum_payment_rule: str | None = None,
    carry_forward_disabled_closing_dates: set[date] | None = None,
    manual_close_dates_by_closing_date: dict[date, date] | None = None,
) -> list[DraftStatement]:
    closed_cycles = enumerate_closed_cycles(
        statement_day=statement_day,
        payment_due_day=payment_due_day,
        first_cycle_start=first_cycle_start,
        as_of=as_of,
    )
    cycles = [
        *closed_cycles,
        current_open_cycle(
            statement_day=statement_day,
            payment_due_day=payment_due_day,
            as_of=as_of,
        ),
    ]
    account_id_str = str(account_id)
    carried_balance = _q2(opening_owed)
    no_carry_closings = carry_forward_disabled_closing_dates or set()
    manual_close_dates = manual_close_dates_by_closing_date or {}
    drafts: list[DraftStatement] = []

    def manual_close_date(cycle: CardCycle) -> date | None:
        return manual_close_dates.get(cycle.closing_date)

    def next_cycle_after(cycle: CardCycle) -> CardCycle:
        next_year, next_month = _month_with_delta(
            cycle.closing_date.year,
            cycle.closing_date.month,
            1,
        )
        closing_date = _day_in_month(next_year, next_month, statement_day)
        return CardCycle(
            cycle_start=cycle.closing_date,
            closing_date=closing_date,
            due_date=compute_due_date(closing_date, payment_due_day),
        )

    while True:
        last_cycle = cycles[-1]
        closed_on = manual_close_date(last_cycle)
        if (
            closed_on is None
            or closed_on > as_of
            or closed_on > last_cycle.closing_date
        ):
            break
        cycles.append(next_cycle_after(last_cycle))

    def effective_credit_cycle_start(cycle_index: int) -> date:
        if cycle_index <= 0:
            return cycles[cycle_index].cycle_start
        prior_manual_close = manual_close_date(cycles[cycle_index - 1])
        return prior_manual_close or cycles[cycle_index].cycle_start

    def effective_charge_cycle_start(cycle_index: int) -> date:
        if cycle_index <= 0:
            return cycles[cycle_index].cycle_start
        prior_cycle = cycles[cycle_index - 1]
        prior_manual_close = manual_close_date(prior_cycle)
        if (
            prior_manual_close is not None
            and prior_manual_close <= prior_cycle.closing_date
        ):
            return prior_manual_close
        return cycles[cycle_index].cycle_start

    def effective_charge_cycle_end(cycle: CardCycle) -> tuple[date, bool]:
        closed_on = manual_close_date(cycle)
        if closed_on is not None and closed_on <= cycle.closing_date:
            return closed_on, False
        return cycle.closing_date, True

    def is_card_charge(flow: dict[str, Any]) -> bool:
        tx_type = str(flow.get("type") or "").lower()
        return (
            tx_type == "expense"
            and str(flow.get("source_account_id")) == account_id_str
        )

    def is_card_credit(flow: dict[str, Any]) -> bool:
        tx_type = str(flow.get("type") or "").lower()
        source_account_id = flow.get("source_account_id")
        destination_account_id = flow.get("destination_account_id")
        if tx_type == "income" and str(source_account_id) == account_id_str:
            return True
        return (
            str(destination_account_id) == account_id_str
            and str(source_account_id) != account_id_str
        )

    def charge_cycle(flow_date: date) -> CardCycle | None:
        for index, candidate in enumerate(cycles):
            starts_on = effective_charge_cycle_start(index)
            ends_on, includes_end = effective_charge_cycle_end(candidate)
            if starts_on <= flow_date < ends_on:
                return candidate
            if includes_end and flow_date == ends_on:
                return candidate
        return None

    def credit_cycle(flow_date: date) -> CardCycle | None:
        for candidate in cycles:
            if candidate.closing_date <= flow_date <= candidate.due_date:
                closed_on = manual_close_date(candidate)
                if closed_on is not None and flow_date >= closed_on:
                    continue
                return candidate
        for index, candidate in enumerate(cycles):
            starts_on = effective_credit_cycle_start(index)
            ends_on = manual_close_date(candidate) or candidate.closing_date
            if starts_on <= flow_date < ends_on:
                return candidate
        return None

    for cycle in cycles:
        new_charges = Decimal("0.00")
        payments = Decimal("0.00")
        for flow in flows:
            flow_date = flow.get("date")
            if flow_date is None:
                continue
            amount = _q2(flow.get("amount"))

            if is_card_charge(flow) and charge_cycle(flow_date) == cycle:
                new_charges += amount
            elif is_card_credit(flow) and credit_cycle(flow_date) == cycle:
                # Every positive card inflow is a payment. It never reduces the
                # statement's owed amount; over/under payment carries forward.
                payments += amount

        billed_balance = _q2(carried_balance + new_charges)
        statement_balance = max(billed_balance, Decimal("0.00")).quantize(
            _CENT,
            rounding=ROUND_HALF_UP,
        )
        remaining_balance = _q2(billed_balance - payments)
        draft = DraftStatement(
            cycle=cycle,
            previous_balance=_q2(carried_balance),
            new_charges=_q2(new_charges),
            payments_credits=_q2(payments),
            statement_balance=statement_balance,
            minimum_payment_due=compute_minimum_payment(
                max(remaining_balance, Decimal("0.00")),
                minimum_payment_fixed_amount,
                minimum_payment_rule,
            ),
            is_open=cycle.closing_date > as_of
            and (
                manual_close_date(cycle) is None
                or manual_close_date(cycle) > as_of
            ),
            paid_amount=_q2(payments),
        )
        drafts.append(draft)
        carried_balance = (
            Decimal("0.00")
            if cycle.closing_date in no_carry_closings
            else remaining_balance
        )

    # A card payment made after a statement's grace window is date-owned by a
    # later cycle, but it still settles debt carried from older statements.
    # Apply later-cycle inflows FIFO to every statement whose balance remained
    # in the carry chain. ``payments_credits`` stays date-owned so the cash-flow
    # audit remains exact; ``paid_amount`` becomes the effective amount applied
    # to that statement and prevents a settled historical balance being paid
    # again. A disabled carry boundary deliberately stops this look-ahead.
    effective_drafts: list[DraftStatement] = []
    for index, draft in enumerate(drafts):
        carry_horizon = len(drafts) - 1
        for candidate_index in range(index, len(drafts)):
            if drafts[candidate_index].cycle.closing_date in no_carry_closings:
                carry_horizon = candidate_index
                break
        later_payments = sum(
            (
                candidate.payments_credits
                for candidate in drafts[index : carry_horizon + 1]
            ),
            Decimal("0.00"),
        )
        applied_to_statement = min(draft.statement_balance, _q2(later_payments))
        effective_drafts.append(
            replace(
                draft,
                paid_amount=max(draft.paid_amount, applied_to_statement),
            )
        )

    return effective_drafts
