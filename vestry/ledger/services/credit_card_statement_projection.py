"""Authoritative lifecycle and reminder projection for card statements."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from vestry.ledger.currencies import quantize_currency_amount

CycleState = Literal["open", "naturally_closed", "manually_closed"]
ObligationState = Literal["forecast", "unpaid", "partially_paid", "paid"]
ReminderDisposition = Literal["active", "user_suppressed"]
ReminderState = Literal[
    "not_eligible",
    "upcoming",
    "overdue",
    "suppressed",
    "resolved",
]


@dataclass(frozen=True, slots=True)
class CreditCardStatementProjection:
    """A read projection that keeps accounting and reminder axes separate."""

    cycle_state: CycleState
    obligation_state: ObligationState
    payment_attribution_basis: Literal["effective_fifo_allocated"]
    remaining_due: Decimal
    reminder_state: ReminderState
    reminder_reason: str
    recommendation_allowed: bool


def reminder_disposition_from_user_controls(
    *,
    carry_forward_disabled: bool,
    manual_close_date: date | None,
) -> tuple[ReminderDisposition, str | None]:
    """Project the explicit suppression state from reversible user controls."""

    sources: list[str] = []
    if carry_forward_disabled:
        sources.append("carry_forward_disabled")
    if manual_close_date is not None:
        sources.append("manual_close")
    if not sources:
        return "active", None
    return "user_suppressed", "+".join(sources)


def project_credit_card_statement(
    *,
    statement_balance: Decimal,
    effective_paid_amount: Decimal,
    closing_date: date,
    due_date: date,
    manual_close_date: date | None,
    reminder_disposition: str,
    as_of: date,
    currency: str,
) -> CreditCardStatementProjection:
    """Classify one statement using effective FIFO settlement for reminders."""

    balance = quantize_currency_amount(Decimal(statement_balance), currency)
    paid = quantize_currency_amount(Decimal(effective_paid_amount), currency)
    remaining = max(
        quantize_currency_amount(balance - paid, currency),
        Decimal("0"),
    )

    manually_closed = manual_close_date is not None and manual_close_date <= as_of
    if manually_closed:
        cycle_state: CycleState = "manually_closed"
    elif closing_date <= as_of:
        cycle_state = "naturally_closed"
    else:
        cycle_state = "open"

    if cycle_state == "open":
        obligation_state: ObligationState = "forecast"
        return CreditCardStatementProjection(
            cycle_state=cycle_state,
            obligation_state=obligation_state,
            payment_attribution_basis="effective_fifo_allocated",
            remaining_due=remaining,
            reminder_state="not_eligible",
            reminder_reason="open_cycle_forecast",
            recommendation_allowed=False,
        )

    if remaining <= Decimal("0"):
        obligation_state = "paid"
        return CreditCardStatementProjection(
            cycle_state=cycle_state,
            obligation_state=obligation_state,
            payment_attribution_basis="effective_fifo_allocated",
            remaining_due=remaining,
            reminder_state="resolved",
            reminder_reason="settled_with_effective_fifo_payments",
            recommendation_allowed=False,
        )

    obligation_state = "partially_paid" if paid > Decimal("0") else "unpaid"
    if reminder_disposition != "active":
        return CreditCardStatementProjection(
            cycle_state=cycle_state,
            obligation_state=obligation_state,
            payment_attribution_basis="effective_fifo_allocated",
            remaining_due=remaining,
            reminder_state="suppressed",
            reminder_reason="user_suppressed",
            recommendation_allowed=False,
        )

    reminder_state: ReminderState = "overdue" if due_date < as_of else "upcoming"
    return CreditCardStatementProjection(
        cycle_state=cycle_state,
        obligation_state=obligation_state,
        payment_attribution_basis="effective_fifo_allocated",
        remaining_due=remaining,
        reminder_state=reminder_state,
        reminder_reason=(
            "positive_remaining_after_due_date"
            if reminder_state == "overdue"
            else "positive_remaining_before_or_on_due_date"
        ),
        recommendation_allowed=True,
    )


__all__ = [
    "CreditCardStatementProjection",
    "CycleState",
    "ObligationState",
    "ReminderDisposition",
    "ReminderState",
    "project_credit_card_statement",
    "reminder_disposition_from_user_controls",
]
