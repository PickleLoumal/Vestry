"""Pure helpers for credit-card statement cycles and payment amounts."""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field, replace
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
    # The issuer formula is not represented in this model. Until it is, use the
    # full remaining balance as a conservative fallback rather than inventing a
    # minimum and presenting it as the issuer's requirement.
    return _money(balance, currency=currency)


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
) -> Decimal:
    remaining_due = remaining_statement_due(
        statement_balance=statement_balance,
        paid_amount=paid_amount,
        currency=currency,
    )
    if mode == "minimum":
        minimum_remaining = max(
            _money(minimum_due, currency=currency)
            - max(_money(paid_amount, currency=currency), Decimal("0")),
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
    carry_forward_disabled_closing_dates: set[date] | None = None,
    manual_close_dates_by_closing_date: dict[date, date] | None = None,
    confirmed_balances_by_closing_date: dict[date, Decimal] | None = None,
    confirmed_minimums_by_closing_date: dict[date, Decimal] | None = None,
    preserved_cycles: list[CardCycle] | None = None,
    currency: str,
) -> list[DraftStatement]:
    preserved = preserved_cycles or []
    if statement_day is None or payment_due_day is None:
        cycles = preserved
    else:
        closed_cycles = enumerate_closed_cycles(
            statement_day=statement_day,
            payment_due_day=payment_due_day,
            first_cycle_start=preserved[-1].closing_date
            if preserved
            else first_cycle_start,
            as_of=as_of,
        )
        open_cycle_start = (
            closed_cycles[-1].closing_date
            if closed_cycles
            else (preserved[-1].closing_date if preserved else first_cycle_start)
        )
        open_closing_date = _next_closing_after(open_cycle_start, statement_day)
        cycles = [
            *preserved,
            *closed_cycles,
            CardCycle(
                cycle_start=open_cycle_start,
                closing_date=open_closing_date,
                due_date=compute_due_date(open_closing_date, payment_due_day),
            ),
        ]
    carried_balance = _money(opening_owed, currency=currency)
    no_carry_closings = carry_forward_disabled_closing_dates or set()
    manual_close_dates = manual_close_dates_by_closing_date or {}
    confirmed_balances = confirmed_balances_by_closing_date or {}
    drafts: list[DraftStatement] = []

    def manual_close_date(cycle: CardCycle) -> date | None:
        return manual_close_dates.get(cycle.closing_date)

    def next_cycle_after(cycle: CardCycle) -> CardCycle:
        closing_date = _next_closing_after(cycle.closing_date, statement_day)
        return CardCycle(
            cycle_start=cycle.closing_date,
            closing_date=closing_date,
            due_date=compute_due_date(closing_date, payment_due_day),
        )

    while cycles and statement_day is not None and payment_due_day is not None:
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

    def is_cash_payment(flow: dict[str, Any]) -> bool:
        """Cash settlement is narrower than a positive card adjustment.

        Merchant refunds and rewards reduce debt but must not be reported as
        money paid from a funding account. Corrections have a separate bucket.
        """
        entry_kind = str(flow.get("entry_kind") or "").lower()
        source_type = str(flow.get("source_type") or "").lower()
        return (
            entry_kind in {"transfer", "credit_card_payment"}
            and source_type != "installment"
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

    def credit_cycle(flow_date: date, flow: dict[str, Any]) -> CardCycle | None:
        # Explicit settlement owns its statement, including late payments.
        # The transaction retains its real posting date for the cash audit.
        if is_cash_payment(flow):
            for candidate in cycles:
                if candidate.closing_date == flow.get("payment_closing_date"):
                    return candidate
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
        cash_payments = Decimal("0.00")
        statement_credits = Decimal("0.00")
        balance_correction_amount = Decimal("0.00")
        targeted_correction_amount = Decimal("0.00")
        charge_ids: list[str] = []
        credit_ids: list[str] = []
        correction_ids: list[str] = []
        for flow in flows:
            flow_date = flow.get("date")
            if flow_date is None:
                continue
            flow_currency = str(flow.get("card_currency") or "").upper()
            if flow_currency != currency:
                raise ValueError(
                    "Credit-card statement flow currency must match the card account"
                )
            amount_signed = _money(
                flow.get("card_amount_signed"),
                currency=currency,
            )
            amount = abs(amount_signed)

            # Corrections adjust the balance on their posting date. Keep both
            # signs separate from purchases, issuer credits, and actual cash.
            if str(flow.get("entry_kind") or "").lower() == "reconciliation":
                target = flow.get("correction_closing_date")
                owner = (
                    next((c for c in cycles if c.closing_date == target), None)
                    if target
                    else charge_cycle(flow_date)
                )
                if owner == cycle:
                    balance_correction_amount += amount_signed
                    if target:
                        targeted_correction_amount += amount_signed
                    if flow.get("transaction_id"):
                        correction_ids.append(str(flow["transaction_id"]))
            elif amount_signed < 0 and charge_cycle(flow_date) == cycle:
                new_charges += amount
                if flow.get("transaction_id"):
                    charge_ids.append(str(flow["transaction_id"]))
            elif amount_signed > 0 and credit_cycle(flow_date, flow) == cycle:
                if flow.get("transaction_id"):
                    credit_ids.append(str(flow["transaction_id"]))
                if is_cash_payment(flow):
                    cash_payments += amount
                else:
                    statement_credits += amount

        billed_balance = _money(carried_balance + new_charges, currency=currency)
        credited_balance = _money(
            billed_balance - statement_credits - balance_correction_amount,
            currency=currency,
        )
        if cycle.closing_date in confirmed_balances:
            # An explicitly confirmed amount is independent of an incomplete
            # transaction import. Only corrections targeting it amend it.
            credited_balance = _money(
                confirmed_balances[cycle.closing_date] - targeted_correction_amount,
                currency=currency,
            )
        statement_balance = _money(
            max(credited_balance, Decimal("0")),
            currency=currency,
        )
        remaining_balance = _money(
            credited_balance - cash_payments,
            currency=currency,
        )
        activity_ids = set(charge_ids + credit_ids + correction_ids)
        draft = DraftStatement(
            cycle=cycle,
            previous_balance=_money(carried_balance, currency=currency),
            new_charges=_money(new_charges, currency=currency),
            payments_credits=_money(
                cash_payments + statement_credits,
                currency=currency,
            ),
            statement_balance=statement_balance,
            minimum_payment_due=min(
                statement_balance,
                (confirmed_minimums_by_closing_date or {}).get(
                    cycle.closing_date,
                    compute_minimum_payment(
                        statement_balance,
                        minimum_payment_fixed_amount,
                        minimum_payment_rule,
                        currency=currency,
                    ),
                ),
            ),
            is_open=cycle.closing_date > as_of
            and (manual_close_date(cycle) is None or manual_close_date(cycle) > as_of),
            paid_amount=_money(cash_payments, currency=currency),
            cash_payments=_money(cash_payments, currency=currency),
            statement_credits=_money(statement_credits, currency=currency),
            balance_correction_amount=_money(
                targeted_correction_amount
                if cycle.closing_date in confirmed_balances
                else balance_correction_amount,
                currency=currency,
            ),
            charge_transaction_ids=tuple(charge_ids),
            credit_transaction_ids=tuple(credit_ids),
            correction_transaction_ids=tuple(correction_ids),
            activity_amounts={
                str(flow["transaction_id"]): _money(
                    flow["card_amount_signed"], currency=currency
                )
                for flow in flows
                if str(flow.get("transaction_id")) in activity_ids
            },
            correction_activity_total=_money(
                balance_correction_amount, currency=currency
            ),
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
                candidate.cash_payments
                for candidate in drafts[index : carry_horizon + 1]
            ),
            Decimal("0.00"),
        )
        applied_to_statement = min(
            draft.statement_balance,
            _money(later_payments, currency=currency),
        )
        effective_drafts.append(
            replace(
                draft,
                paid_amount=max(draft.paid_amount, applied_to_statement),
            )
        )

    return effective_drafts
