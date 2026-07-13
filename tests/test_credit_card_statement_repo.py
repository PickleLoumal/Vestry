from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

import pytest

from vestry.ledger.models import CreditCardStatementModel
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.services.credit_card_statements import CardCycle, DraftStatement


def test_statement_repo_serializes_closed_statement_row() -> None:
    row = CreditCardStatementModel(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        cycle_start_date=date(2026, 4, 16),
        closing_date=date(2026, 5, 16),
        due_date=date(2026, 6, 8),
        previous_balance=Decimal("1000.00"),
        new_charges=Decimal("500.00"),
        payments_credits=Decimal("0.00"),
        statement_balance=Decimal("1500.00"),
        minimum_payment_due=Decimal("400.00"),
        paid_amount=Decimal("0.00"),
        status="closed",
        source="derived",
        is_confirmed=False,
        carry_forward_disabled=True,
        carry_forward_note="Do not roll into July",
        carry_forward_updated_at=datetime(2026, 6, 14, 10, 0, 0),
        manual_close_date=date(2026, 6, 20),
        manual_close_note="Start July cycle early",
        manual_close_updated_at=datetime(2026, 6, 20, 9, 30, 0),
    )

    payload = CreditCardStatementRepository()._statement_to_dict(row, is_open=False)

    assert payload["id"] == str(row.id)
    assert payload["cycle_start_date"] == "2026-04-16"
    assert payload["closing_date"] == "2026-05-16"
    assert payload["statement_balance"] == 1500.0
    assert payload["payment_progress_label"] == "0% paid"
    assert payload["payment_progress_kind"] == "paid"
    assert payload["payment_progress_paid_percent"] == 0
    assert payload["payment_progress_overpaid_percent"] == 0
    assert payload["is_open"] is False
    assert payload["carry_forward_disabled"] is True
    assert payload["carry_forward_note"] == "Do not roll into July"
    assert payload["carry_forward_updated_at"] == "2026-06-14T10:00:00"
    assert payload["manually_closed"] is True
    assert payload["manual_close_date"] == "2026-06-20"
    assert payload["manual_close_note"] == "Start July cycle early"
    assert payload["manual_close_updated_at"] == "2026-06-20T09:30:00"


def test_statement_repo_serializes_open_row_with_persisted_id() -> None:
    # The open cycle is now a real persisted row (so it can be paid through the
    # same pipeline); is_open is derived from the closing date at read time.
    row = CreditCardStatementModel(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        cycle_start_date=date(2026, 5, 16),
        closing_date=date(2026, 6, 16),
        due_date=date(2026, 7, 8),
        previous_balance=Decimal("1000.00"),
        new_charges=Decimal("500.00"),
        payments_credits=Decimal("0.00"),
        statement_balance=Decimal("1500.00"),
        minimum_payment_due=Decimal("400.00"),
        paid_amount=Decimal("0.00"),
        status="open",
        source="derived",
        is_confirmed=False,
    )

    payload = CreditCardStatementRepository()._statement_to_dict(row, is_open=True)

    assert payload["id"] == str(row.id)
    assert payload["status"] == "open"
    assert payload["is_open"] is True
    assert payload["statement_balance"] == 1500.0


def test_row_is_open_tracks_closing_date_against_as_of() -> None:
    repo = CreditCardStatementRepository()
    open_row = _persisted_statement_row(date(2026, 6, 16))
    closed_row = _persisted_statement_row(date(2026, 5, 16))
    on_closing = _persisted_statement_row(date(2026, 5, 31))
    manually_closed = _persisted_statement_row(date(2026, 6, 16))
    manually_closed.manual_close_date = date(2026, 5, 20)
    as_of = date(2026, 5, 31)
    assert repo._row_is_open(open_row, as_of) is True
    assert repo._row_is_open(closed_row, as_of) is False
    # closing_date == as_of means the cycle has closed (matches draft is_open).
    assert repo._row_is_open(on_closing, as_of) is False
    assert repo._row_is_open(manually_closed, as_of) is False


def test_validate_manual_close_date_rejects_after_due_date() -> None:
    row = CreditCardStatementModel(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        cycle_start_date=date(2026, 6, 14),
        closing_date=date(2026, 7, 14),
        due_date=date(2026, 8, 8),
        previous_balance=Decimal("0.00"),
        new_charges=Decimal("0.00"),
        payments_credits=Decimal("0.00"),
        statement_balance=Decimal("0.00"),
        minimum_payment_due=Decimal("0.00"),
        paid_amount=Decimal("0.00"),
        status="open",
        source="derived",
        is_confirmed=False,
    )

    CreditCardStatementRepository._validate_manual_close_date(row, date(2026, 8, 8))
    with pytest.raises(ValueError, match="later than due date"):
        CreditCardStatementRepository._validate_manual_close_date(
            row,
            date(2026, 8, 9),
        )


def test_statement_payload_limits_manual_close_actions_to_active_window() -> None:
    row = _persisted_statement_row(
        date(2026, 7, 14),
        due_date=date(2026, 8, 8),
        statement_balance=Decimal("1000.00"),
    )
    repo = CreditCardStatementRepository()

    actionable = repo._statement_to_dict(
        row,
        is_open=True,
        as_of=date(2026, 7, 20),
    )
    expired = repo._statement_to_dict(
        row,
        is_open=False,
        as_of=date(2026, 8, 9),
    )

    assert actionable["manual_close_actionable"] is True
    assert expired["manual_close_actionable"] is False


def test_manual_close_rejects_backdating_an_expired_statement() -> None:
    row = _persisted_statement_row(
        date(2026, 4, 1),
        due_date=date(2026, 4, 8),
        statement_balance=Decimal("3075.66"),
    )

    with pytest.raises(ValueError, match="active billing window"):
        CreditCardStatementRepository._validate_manual_close_date(
            row,
            date(2026, 4, 8),
            as_of=date(2026, 7, 14),
        )


def test_validate_confirmed_statement_input_rejects_negative_amounts() -> None:
    with pytest.raises(ValueError, match="Statement balance cannot be negative"):
        CreditCardStatementRepository._validate_confirmed_statement_input(
            statement_balance=Decimal("-0.01"),
            closing_date=date(2026, 7, 14),
            due_date=date(2026, 8, 8),
            minimum_payment_due=Decimal("0.00"),
        )

    with pytest.raises(ValueError, match="Minimum payment due cannot be negative"):
        CreditCardStatementRepository._validate_confirmed_statement_input(
            statement_balance=Decimal("100.00"),
            closing_date=date(2026, 7, 14),
            due_date=date(2026, 8, 8),
            minimum_payment_due=Decimal("-0.01"),
        )


def test_validate_confirmed_statement_input_rejects_due_before_closing() -> None:
    with pytest.raises(ValueError, match="due date cannot precede closing date"):
        CreditCardStatementRepository._validate_confirmed_statement_input(
            statement_balance=Decimal("100.00"),
            closing_date=date(2026, 7, 14),
            due_date=date(2026, 7, 13),
            minimum_payment_due=Decimal("10.00"),
        )


def test_timeline_state_marks_latest_closed_statement_active() -> None:
    rows = [
        _persisted_statement_row(date(2026, 6, 14), due_date=date(2026, 7, 8)),
        _persisted_statement_row(date(2026, 5, 14), due_date=date(2026, 6, 8)),
        _persisted_statement_row(date(2026, 4, 14), due_date=date(2026, 5, 8)),
    ]

    assert CreditCardStatementRepository._timeline_segment_states(
        rows,
        date(2026, 6, 1),
    ) == ["pending", "active", "inactive"]
    assert CreditCardStatementRepository._timeline_segment_states(
        rows,
        date(2026, 6, 14),
    ) == ["active", "inactive", "inactive"]
    assert CreditCardStatementRepository._timeline_node_states(
        ["pending", "active", "inactive"]
    ) == ["pending", "active", "inactive"]
    assert CreditCardStatementRepository._timeline_node_states(
        ["active", "inactive", "inactive"]
    ) == ["active", "inactive", "inactive"]


def test_timeline_state_advances_past_settled_due_statement() -> None:
    # May statement: due Jun 8, fully paid. On Jun 10 the active marker must
    # advance to the open June cycle even though June has not closed yet.
    rows = [
        _persisted_statement_row(
            date(2026, 6, 14),
            due_date=date(2026, 7, 8),
            statement_balance=Decimal("950.84"),
        ),
        _persisted_statement_row(
            date(2026, 5, 14),
            due_date=date(2026, 6, 8),
            statement_balance=Decimal("2524.38"),
            paid_amount=Decimal("2524.38"),
        ),
        _persisted_statement_row(
            date(2026, 4, 14),
            due_date=date(2026, 5, 8),
            statement_balance=Decimal("100.00"),
            paid_amount=Decimal("100.00"),
        ),
    ]

    assert CreditCardStatementRepository._timeline_segment_states(
        rows,
        date(2026, 6, 10),
    ) == ["active", "inactive", "inactive"]
    assert CreditCardStatementRepository._timeline_node_states(
        ["active", "inactive", "inactive"]
    ) == ["active", "inactive", "inactive"]


def test_timeline_state_keeps_unpaid_past_due_statement_active() -> None:
    # Past-due but NOT settled: the active marker must stay on the overdue
    # statement so the user sees what still needs paying.
    rows = [
        _persisted_statement_row(
            date(2026, 6, 14),
            due_date=date(2026, 7, 8),
            statement_balance=Decimal("950.84"),
        ),
        _persisted_statement_row(
            date(2026, 5, 14),
            due_date=date(2026, 6, 8),
            statement_balance=Decimal("2524.38"),
            paid_amount=Decimal("1000.00"),
        ),
        _persisted_statement_row(
            date(2026, 4, 14),
            due_date=date(2026, 5, 8),
            statement_balance=Decimal("100.00"),
            paid_amount=Decimal("100.00"),
        ),
    ]

    assert CreditCardStatementRepository._timeline_segment_states(
        rows,
        date(2026, 6, 10),
    ) == ["pending", "active", "inactive"]


def test_status_for_draft_open_cycle_is_open() -> None:
    repo = CreditCardStatementRepository()
    draft = DraftStatement(
        cycle=CardCycle(
            cycle_start=date(2026, 5, 16),
            closing_date=date(2026, 6, 16),
            due_date=date(2026, 7, 8),
        ),
        previous_balance=Decimal("0.00"),
        new_charges=Decimal("500.00"),
        payments_credits=Decimal("0.00"),
        statement_balance=Decimal("500.00"),
        minimum_payment_due=Decimal("500.00"),
        is_open=True,
        paid_amount=Decimal("0.00"),
    )
    assert repo._status_for_draft(draft, date(2026, 5, 31)) == "open"


def test_status_for_draft_closed_cycle_delegates_to_derived() -> None:
    repo = CreditCardStatementRepository()
    draft = _closed_status_draft(Decimal("1000.00"), Decimal("0.00"))
    assert repo._status_for_draft(draft, date(2026, 5, 20)) == "unpaid"


def _closed_status_draft(
    statement_balance: Decimal,
    paid_amount: Decimal,
    *,
    due_date: date = date(2026, 6, 8),
) -> DraftStatement:
    return DraftStatement(
        cycle=CardCycle(
            cycle_start=date(2026, 4, 16),
            closing_date=date(2026, 5, 16),
            due_date=due_date,
        ),
        previous_balance=Decimal("0.00"),
        new_charges=statement_balance,
        payments_credits=paid_amount,
        statement_balance=statement_balance,
        minimum_payment_due=Decimal("0.00"),
        is_open=False,
        paid_amount=paid_amount,
    )


def test_derived_status_paid_when_remaining_non_positive() -> None:
    repo = CreditCardStatementRepository()
    draft = _closed_status_draft(Decimal("1000.00"), Decimal("1000.00"))
    assert repo._derived_status(draft, date(2026, 5, 20)) == "paid"


def test_derived_status_unpaid_when_nothing_paid_before_due() -> None:
    repo = CreditCardStatementRepository()
    draft = _closed_status_draft(Decimal("1000.00"), Decimal("0.00"))
    assert repo._derived_status(draft, date(2026, 5, 20)) == "unpaid"


def test_derived_status_partially_paid_before_due() -> None:
    repo = CreditCardStatementRepository()
    draft = _closed_status_draft(Decimal("1000.00"), Decimal("400.00"))
    assert repo._derived_status(draft, date(2026, 5, 20)) == "partially_paid"


def test_derived_status_overdue_when_past_due_with_remaining() -> None:
    repo = CreditCardStatementRepository()
    draft = _closed_status_draft(
        Decimal("1000.00"), Decimal("400.00"), due_date=date(2026, 6, 8)
    )
    assert repo._derived_status(draft, date(2026, 6, 9)) == "overdue"


def _persisted_statement_row(
    closing_date: date,
    *,
    due_date: date | None = None,
    statement_balance: Decimal = Decimal("0.00"),
    paid_amount: Decimal = Decimal("0.00"),
    source: str = "derived",
    is_confirmed: bool = False,
) -> CreditCardStatementModel:
    return CreditCardStatementModel(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        cycle_start_date=closing_date,
        closing_date=closing_date,
        due_date=due_date or closing_date,
        previous_balance=Decimal("0.00"),
        new_charges=Decimal("0.00"),
        payments_credits=Decimal("0.00"),
        statement_balance=statement_balance,
        minimum_payment_due=Decimal("0.00"),
        paid_amount=paid_amount,
        status="unpaid",
        source=source,
        is_confirmed=is_confirmed,
    )


def test_is_stale_derived_flags_old_closing_not_in_current_cycle_set() -> None:
    # After a statement-day change the old closing date no longer matches any
    # current cycle -> the derived snapshot is stale and must be pruned.
    repo = CreditCardStatementRepository()
    row = _persisted_statement_row(date(2026, 5, 12))
    current = {date(2026, 5, 16), date(2026, 4, 16)}
    assert repo._is_stale_derived(row, current) is True


def test_is_stale_derived_keeps_current_cycle_row() -> None:
    repo = CreditCardStatementRepository()
    row = _persisted_statement_row(date(2026, 5, 16))
    current = {date(2026, 5, 16)}
    assert repo._is_stale_derived(row, current) is False


def test_is_stale_derived_keeps_confirmed_snapshot_even_when_orphaned() -> None:
    repo = CreditCardStatementRepository()
    row = _persisted_statement_row(
        date(2026, 5, 12), source="reconciled", is_confirmed=True
    )
    current = {date(2026, 5, 16)}
    assert repo._is_stale_derived(row, current) is False
