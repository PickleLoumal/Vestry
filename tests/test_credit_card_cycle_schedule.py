from datetime import date

from vestry.ledger.services.credit_card_statements import CardCycle, statement_cycles


def test_recorded_bank_cycle_remains_authoritative_after_date_anchor():
    anchor = CardCycle(date(2026, 9, 19), date(2026, 10, 22), date(2026, 11, 6))
    bank_cycle = CardCycle(date(2026, 9, 19), date(2026, 10, 24), date(2026, 11, 8))
    cycles = statement_cycles(
        statement_day=22,
        payment_due_day=6,
        first_cycle_start=anchor.cycle_start,
        as_of=date(2026, 11, 1),
        schedule_anchor=anchor,
        preserved_cycles=[bank_cycle],
    )
    assert cycles == [
        bank_cycle,
        CardCycle(date(2026, 10, 24), date(2026, 11, 24), date(2026, 12, 8)),
    ]


def test_explicit_cycle_keeps_exact_dates_and_repeats_calendar_months():
    anchor = CardCycle(date(2026, 9, 19), date(2026, 10, 22), date(2026, 11, 6))
    cycles = statement_cycles(
        statement_day=19,
        payment_due_day=3,
        first_cycle_start=anchor.cycle_start,
        as_of=date(2026, 12, 1),
        schedule_anchor=anchor,
    )
    assert cycles == [
        anchor,
        CardCycle(date(2026, 10, 22), date(2026, 11, 22), date(2026, 12, 6)),
        CardCycle(date(2026, 11, 22), date(2026, 12, 22), date(2027, 1, 6)),
    ]


def test_february_clamps_without_losing_original_day_or_due_month_offset():
    anchor = CardCycle(date(2028, 1, 1), date(2028, 1, 31), date(2028, 3, 5))
    cycles = statement_cycles(
        statement_day=None,
        payment_due_day=None,
        first_cycle_start=anchor.cycle_start,
        as_of=date(2028, 3, 1),
        schedule_anchor=anchor,
    )
    assert cycles[1] == CardCycle(
        date(2028, 1, 31), date(2028, 2, 29), date(2028, 4, 5)
    )
    assert cycles[2] == CardCycle(
        date(2028, 2, 29), date(2028, 3, 31), date(2028, 5, 5)
    )


def test_change_applies_from_selected_cycle_and_preserves_earlier_dates():
    previous = CardCycle(date(2026, 8, 19), date(2026, 9, 19), date(2026, 10, 3))
    anchor = CardCycle(date(2026, 9, 19), date(2026, 10, 25), date(2026, 11, 8))
    cycles = statement_cycles(
        statement_day=19,
        payment_due_day=3,
        first_cycle_start=previous.cycle_start,
        as_of=date(2026, 11, 1),
        preserved_cycles=[previous],
        schedule_anchor=anchor,
    )
    assert cycles == [
        previous,
        anchor,
        CardCycle(date(2026, 10, 25), date(2026, 11, 25), date(2026, 12, 8)),
    ]


def test_current_statement_does_not_jump_to_next_month_after_payment_due_date():
    from decimal import Decimal

    from vestry.ledger.services.credit_card_statements import (
        DraftStatement,
        current_statement,
    )

    def draft(cycle, is_open):
        return DraftStatement(
            cycle=cycle,
            is_open=is_open,
            previous_balance=Decimal(0),
            new_charges=Decimal(0),
            payments_credits=Decimal(0),
            statement_balance=Decimal(0),
            minimum_payment_due=Decimal(0),
        )

    issued = draft(
        CardCycle(date(2026, 9, 1), date(2026, 10, 1), date(2026, 10, 8)), False
    )
    upcoming = draft(
        CardCycle(date(2026, 10, 1), date(2026, 11, 1), date(2026, 11, 8)), True
    )
    assert current_statement([issued, upcoming], date(2026, 10, 16)) == issued
