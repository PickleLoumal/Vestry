"""Pure helpers for credit-card statement cycles and payment amounts."""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date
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
    statement_credits: Money = Decimal("0.00")
    balance_correction_amount: Money = Decimal("0.00")
    charge_transaction_ids: tuple[str, ...] = ()
    credit_transaction_ids: tuple[str, ...] = ()
    correction_transaction_ids: tuple[str, ...] = ()
    activity_amounts: dict[str, Decimal] = field(default_factory=dict)
    correction_activity_total: Decimal = Decimal("0")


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


def compute_minimum_payment(
    statement_balance: Decimal,
    minimum_payment_fixed_amount: Decimal | None,
    minimum_payment_rule: str | None = None,
    *,
    currency: str,
) -> Decimal:
    balance = max(_money(statement_balance, currency=currency), Decimal("0"))
    if minimum_payment_rule == "fixed_amount":
        fixed = max(
            _money(minimum_payment_fixed_amount, currency=currency),
            Decimal("0"),
        )
        return _money(min(balance, fixed), currency=currency)
    # No issuer formula or reported minimum means no known minimum option.
    return _money(0, currency=currency)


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
    minimum_paid_amount: Decimal | None = None,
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
                _money(
                    paid_amount if minimum_paid_amount is None else minimum_paid_amount,
                    currency=currency,
                ),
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


def build_statement_drafts(
    *,
    statement_day: int | None,
    payment_due_day: int | None,
    opening_owed: Decimal,
    minimum_payment_fixed_amount: Decimal | None,
    as_of: date,
    flows: list[dict[str, Any]],
    first_cycle_start: date,
    minimum_payment_rule: str | None = None,
    confirmed_balances_by_closing_date: dict[date, Decimal] | None = None,
    confirmed_minimums_by_closing_date: dict[date, Decimal] | None = None,
    preserved_cycles: list[CardCycle] | None = None,
    carry_forward_disabled_closing_dates: set[date] | None = None,
    currency: str,
) -> list[DraftStatement]:
    """Build closing snapshots and subsequent cash settlement from posting dates.

    A closing snapshot already includes every payment through its closing date.
    Target links identify the recorded action; they cannot move its cash date.
    Reminder controls never enter the balance equation.
    """
    cycles = list(preserved_cycles or [])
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

    confirmed = confirmed_balances_by_closing_date or {}
    minimums = confirmed_minimums_by_closing_date or {}
    activities: list[list[dict[str, Any]]] = [[] for _ in cycles]
    cash_flows: list[tuple[date, Decimal, date | None]] = []
    credit_flows: list[tuple[date, Decimal]] = []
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
            and kind in {"transfer", "credit_card_payment"}
            and str(flow.get("source_type") or "").lower() != "installment"
        )
        item = {
            **flow,
            "amount": amount,
            "cash": cash,
            "correction": kind == "reconciliation",
        }
        if cash:
            cash_flows.append((day, amount, flow.get("payment_closing_date")))
        elif amount > 0 and not item["correction"]:
            credit_flows.append((day, amount))
        target = flow.get("correction_closing_date") if item["correction"] else None
        index = (
            next(
                (i for i, cycle in enumerate(cycles) if cycle.closing_date == target),
                None,
            )
            if target
            else None
        )
        if index is None:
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

    disabled = carry_forward_disabled_closing_dates or set()

    def cash_settlement_after(closing: date) -> Decimal:
        return sum(
            (
                amount
                for day, amount, target in cash_flows
                if day > closing
                and not (
                    target is not None
                    and target > closing
                    and any(closing <= boundary < target for boundary in disabled)
                )
            ),
            Decimal(0),
        )

    drafts: list[DraftStatement] = []
    carried = _money(opening_owed, currency=currency)
    closing_balances: dict[date, Decimal] = {}
    for cycle, items in zip(cycles, activities, strict=True):
        charges = -sum(
            (f["amount"] for f in items if f["amount"] < 0 and not f["correction"]),
            Decimal(0),
        )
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
        targeted = sum(
            (
                f["amount"]
                for f in items
                if f["correction"]
                and f.get("correction_closing_date") == cycle.closing_date
            ),
            Decimal(0),
        )
        balance = _money(
            carried + charges - cash - credits - corrections, currency=currency
        )
        if cycle.closing_date in confirmed:
            balance = _money(
                confirmed[cycle.closing_date] - targeted, currency=currency
            )
        closing_balances[cycle.closing_date] = balance
        excluded = Decimal(0)
        if cycle.closing_date > as_of and cycle.closing_date not in confirmed:
            boundary = max(
                (
                    day
                    for day in (carry_forward_disabled_closing_dates or set())
                    if day < cycle.closing_date and day in closing_balances
                ),
                default=None,
            )
            if boundary is not None:
                # Exclude the residual at today's date, not the old gross balance.
                # Payments settle old debt once; issuer snapshots stay intact.
                excluded = (
                    closing_balances[boundary]
                    - cash_settlement_after(boundary)
                    - sum(
                        (amount for day, amount in credit_flows if day > boundary),
                        Decimal(0),
                    )
                )
        billed = max(_money(balance - excluded, currency=currency), Decimal(0))
        # These payments were not yet present in this historical snapshot.
        settled_cash = _money(
            cash_settlement_after(cycle.closing_date), currency=currency
        )
        settled_credits = sum(
            (amount for day, amount in credit_flows if day > cycle.closing_date),
            Decimal(0),
        )
        paid = _money(settled_cash + settled_credits, currency=currency)
        drafts.append(
            DraftStatement(
                cycle=cycle,
                previous_balance=carried,
                new_charges=_money(charges, currency=currency),
                payments_credits=_money(cash + credits, currency=currency),
                statement_balance=billed,
                minimum_payment_due=min(
                    billed,
                    minimums.get(
                        cycle.closing_date,
                        compute_minimum_payment(
                            billed,
                            minimum_payment_fixed_amount,
                            minimum_payment_rule,
                            currency=currency,
                        ),
                    ),
                ),
                is_open=cycle.closing_date > as_of,
                paid_amount=paid,
                cash_payments=_money(cash, currency=currency),
                settlement_cash_payments=settled_cash,
                excluded_carry_amount=_money(excluded, currency=currency),
                statement_credits=_money(credits, currency=currency),
                balance_correction_amount=_money(
                    targeted if cycle.closing_date in confirmed else corrections,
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
                    for f in items
                    if f.get("transaction_id")
                    and f["amount"] > 0
                    and not f["correction"]
                ),
                correction_transaction_ids=tuple(
                    str(f["transaction_id"])
                    for f in items
                    if f.get("transaction_id") and f["correction"]
                ),
                activity_amounts={
                    str(f["transaction_id"]): f["amount"]
                    for f in items
                    if f.get("transaction_id")
                },
                correction_activity_total=_money(corrections, currency=currency),
            )
        )
        carried = balance
    return drafts
