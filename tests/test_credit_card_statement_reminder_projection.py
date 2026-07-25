from __future__ import annotations

from datetime import date
from decimal import Decimal

from vestry.ledger.services.credit_card_statement_projection import (
    project_credit_card_statement,
    reminder_disposition_from_user_controls,
)


def test_projection_separates_finalized_obligation_from_open_cycle_forecast() -> None:
    finalized = project_credit_card_statement(
        statement_balance=Decimal("282.00"),
        effective_paid_amount=Decimal("0.00"),
        closing_date=date(2026, 7, 3),
        due_date=date(2026, 7, 18),
        manual_close_date=None,
        reminder_disposition="active",
        as_of=date(2026, 7, 20),
        currency="CNY",
    )
    forecast = project_credit_card_statement(
        statement_balance=Decimal("930.00"),
        effective_paid_amount=Decimal("0.00"),
        closing_date=date(2026, 8, 3),
        due_date=date(2026, 8, 18),
        manual_close_date=None,
        reminder_disposition="active",
        as_of=date(2026, 7, 20),
        currency="CNY",
    )

    assert finalized.cycle_state == "naturally_closed"
    assert finalized.obligation_state == "unpaid"
    assert finalized.remaining_due == Decimal("282.00")
    assert finalized.reminder_state == "overdue"
    assert finalized.recommendation_allowed is True

    assert forecast.cycle_state == "open"
    assert forecast.obligation_state == "forecast"
    assert forecast.remaining_due == Decimal("930.00")
    assert forecast.reminder_state == "not_eligible"
    assert forecast.recommendation_allowed is False


def test_user_suppressed_manual_close_keeps_debt_but_blocks_reminder_advice() -> None:
    projection = project_credit_card_statement(
        statement_balance=Decimal("282.00"),
        effective_paid_amount=Decimal("0.00"),
        closing_date=date(2026, 8, 3),
        due_date=date(2026, 8, 18),
        manual_close_date=date(2026, 7, 7),
        reminder_disposition="user_suppressed",
        as_of=date(2026, 7, 20),
        currency="CNY",
    )

    assert projection.cycle_state == "manually_closed"
    assert projection.obligation_state == "unpaid"
    assert projection.remaining_due == Decimal("282.00")
    assert projection.reminder_state == "suppressed"
    assert projection.reminder_reason == "user_suppressed"
    assert projection.recommendation_allowed is False


def test_disposition_restores_only_after_all_user_controls_are_restored() -> None:
    both = reminder_disposition_from_user_controls(
        carry_forward_disabled=True,
        manual_close_date=date(2026, 7, 7),
    )
    carry_only = reminder_disposition_from_user_controls(
        carry_forward_disabled=True,
        manual_close_date=None,
    )
    restored = reminder_disposition_from_user_controls(
        carry_forward_disabled=False,
        manual_close_date=None,
    )

    assert both == ("user_suppressed", "carry_forward_disabled+manual_close")
    assert carry_only == ("user_suppressed", "carry_forward_disabled")
    assert restored == ("active", None)


def test_effective_payment_within_currency_precision_resolves_reminder() -> None:
    projection = project_credit_card_statement(
        statement_balance=Decimal("282.00"),
        effective_paid_amount=Decimal("281.999"),
        closing_date=date(2026, 7, 3),
        due_date=date(2026, 7, 18),
        manual_close_date=None,
        reminder_disposition="active",
        as_of=date(2026, 7, 20),
        currency="CNY",
    )

    assert projection.remaining_due == Decimal("0.00")
    assert projection.obligation_state == "paid"
    assert projection.reminder_state == "resolved"
    assert projection.recommendation_allowed is False
