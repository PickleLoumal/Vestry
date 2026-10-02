from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

import vestry.ledger.repositories.credit_card_statement as statement_repository_module
from vestry.ledger.models import CreditCardProfileModel, CreditCardStatementModel
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.services.credit_card_statements import CardCycle, DraftStatement


def _patch_statement_update_session(monkeypatch, row, repo) -> None:
    class Result:
        def scalars(self):
            return self

        def first(self):
            return row

    class Session:
        async def execute(self, _statement):
            return Result()

        async def flush(self) -> None:
            return None

    class Scope:
        async def __aenter__(self):
            return Session()

        async def __aexit__(self, *_args):
            return None

    async def load_account(_session, _account_id):
        return SimpleNamespace(id=row.account_id, currency="CNY")

    monkeypatch.setattr(statement_repository_module, "session_scope", Scope)
    monkeypatch.setattr(repo, "_load_credit_card_account", load_account)


@pytest.mark.asyncio
async def test_upsert_statement_persists_cash_and_issuer_credit_separately() -> None:
    class EmptyResult:
        def scalars(self):
            return self

        def first(self):
            return None

    class RecordingSession:
        def __init__(self) -> None:
            self.added = None

        async def execute(self, _statement):
            return EmptyResult()

        def add(self, row) -> None:
            self.added = row

    session = RecordingSession()
    account = SimpleNamespace(id=uuid.uuid4(), ledger_id=uuid.uuid4())
    draft = DraftStatement(
        cycle=CardCycle(
            cycle_start=date(2026, 6, 14),
            closing_date=date(2026, 7, 14),
            due_date=date(2026, 8, 8),
        ),
        previous_balance=Decimal("1000.00"),
        new_charges=Decimal("500.00"),
        payments_credits=Decimal("250.00"),
        statement_balance=Decimal("1450.00"),
        minimum_payment_due=Decimal("400.00"),
        is_open=False,
        paid_amount=Decimal("200.00"),
        cash_payments=Decimal("200.00"),
        statement_credits=Decimal("50.00"),
    )

    row = await CreditCardStatementRepository()._upsert_statement(
        session,
        account,
        draft,
        date(2026, 7, 20),
    )

    assert row is session.added
    assert row.paid_amount == Decimal("200.00")
    assert row.cash_paid_amount == Decimal("200.00")
    assert row.statement_credit_amount == Decimal("50.00")


@pytest.mark.asyncio
async def test_upsert_open_statement_leaves_unchanged_projection_clean() -> None:
    class ExistingResult:
        def __init__(self, row) -> None:
            self._row = row

        def scalars(self):
            return self

        def first(self):
            return self._row

    class RecordingSession:
        def __init__(self, row) -> None:
            self._row = row

        async def execute(self, _statement):
            return ExistingResult(self._row)

    updated_at = datetime(2026, 7, 20, 9, 30, 0)
    account = SimpleNamespace(id=uuid.uuid4(), ledger_id=uuid.uuid4())
    row = CreditCardStatementModel(
        id=uuid.uuid4(),
        account_id=account.id,
        ledger_id=account.ledger_id,
        cycle_start_date=date(2026, 6, 14),
        closing_date=date(2026, 7, 14),
        due_date=date(2026, 8, 8),
        previous_balance=Decimal("1000.00"),
        new_charges=Decimal("500.00"),
        payments_credits=Decimal("250.00"),
        statement_balance=Decimal("1450.00"),
        minimum_payment_due=Decimal("400.00"),
        paid_amount=Decimal("200.00"),
        cash_paid_amount=Decimal("200.00"),
        statement_credit_amount=Decimal("50.00"),
        status="open",
        source="derived",
        is_confirmed=False,
        updated_at=updated_at,
    )
    draft = DraftStatement(
        cycle=CardCycle(
            cycle_start=row.cycle_start_date,
            closing_date=row.closing_date,
            due_date=row.due_date,
        ),
        previous_balance=row.previous_balance,
        new_charges=row.new_charges,
        payments_credits=row.payments_credits,
        statement_balance=row.statement_balance,
        minimum_payment_due=row.minimum_payment_due,
        is_open=True,
        paid_amount=row.paid_amount,
        cash_payments=row.cash_paid_amount,
        statement_credits=row.statement_credit_amount,
    )

    result = await CreditCardStatementRepository()._upsert_statement(
        RecordingSession(row),
        account,
        draft,
        date(2026, 7, 10),
    )

    assert result is row
    assert row.updated_at == updated_at


async def test_statement_flows_use_card_posting_amount_and_currency() -> None:
    class Result:
        def all(self):
            return [
                SimpleNamespace(
                    transaction_id="test-transaction",
                    correction_closing_date=None,
                    date=date(2026, 4, 20),
                    amount_signed=Decimal("384.25"),
                    currency="HKD",
                    entry_kind="transfer",
                    source_type="installment",
                    payment_closing_date=None,
                )
            ]

    class Session:
        async def execute(self, _statement):
            return Result()

    account = SimpleNamespace(id=uuid.uuid4(), ledger_id=uuid.uuid4())
    flows = await CreditCardStatementRepository()._flows_for_account(
        Session(),
        account=account,
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 30),
    )

    assert flows == [
        {
            "transaction_id": "test-transaction",
            "correction_closing_date": None,
            "date": date(2026, 4, 20),
            "card_amount_signed": Decimal("384.25"),
            "card_currency": "HKD",
            "entry_kind": "transfer",
            "source_type": "installment",
            "payment_closing_date": None,
        }
    ]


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
        paid_amount=Decimal("500.00"),
        cash_paid_amount=Decimal("500.00"),
        statement_credit_amount=Decimal("50.00"),
        status="closed",
        source="derived",
        is_confirmed=False,
        carry_forward_disabled=True,
        carry_forward_note="Do not roll into July",
        carry_forward_updated_at=datetime(2026, 6, 14, 10, 0, 0),
        manual_close_date=date(2026, 6, 20),
        manual_close_note="Start July cycle early",
        manual_close_updated_at=datetime(2026, 6, 20, 9, 30, 0),
        reminder_disposition="user_suppressed",
        reminder_suppression_reason="carry_forward_disabled+manual_close",
        reminder_disposition_updated_at=datetime(2026, 6, 20, 9, 30, 0),
        reminder_suppressed_by_actor="user-1",
    )

    payload = CreditCardStatementRepository()._statement_to_dict(
        row, is_open=False, currency="USD"
    )

    assert payload["id"] == str(row.id)
    assert payload["cycle_start_date"] == "2026-04-16"
    assert payload["closing_date"] == "2026-05-16"
    assert payload["statement_balance"] == 1500.0
    assert payload["cash_paid_amount"] == 500.0
    assert payload["statement_credit_amount"] == 50.0
    assert payload["signed_remainder"] == 950.0
    assert payload["remaining_due"] == 1000.0
    assert payload["paid_amount"] == 500.0
    assert payload["payment_progress_label"] == "33% paid"
    assert payload["payment_progress_kind"] == "paid"
    assert payload["payment_progress_paid_percent"] == 33
    assert payload["payment_progress_overpaid_percent"] == 0
    assert payload["is_open"] is False
    assert payload["carry_forward_disabled"] is True
    assert payload["carry_forward_note"] == "Do not roll into July"
    assert payload["carry_forward_updated_at"] == "2026-06-14T10:00:00"
    assert payload["manually_closed"] is True
    assert payload["manual_close_date"] == "2026-06-20"
    assert payload["manual_close_note"] == "Start July cycle early"
    assert payload["manual_close_updated_at"] == "2026-06-20T09:30:00"
    assert payload["effective_paid_amount"] == 500.0
    assert payload["settlement_remaining_due"] == 1000.0
    assert payload["cycle_state"] == "manually_closed"
    assert payload["obligation_state"] == "partially_paid"
    assert payload["payment_attribution_basis"] == "effective_fifo_allocated"
    assert payload["reminder_disposition"] == "user_suppressed"
    assert payload["reminder_suppression_reason"] == (
        "carry_forward_disabled+manual_close"
    )
    assert payload["reminder_state"] == "suppressed"
    assert payload["recommendation_allowed"] is False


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

    payload = CreditCardStatementRepository()._statement_to_dict(
        row, is_open=True, currency="USD"
    )

    assert payload["id"] == str(row.id)
    assert payload["status"] == "open"
    assert payload["is_open"] is True
    assert payload["statement_balance"] == 1500.0


@pytest.mark.asyncio
async def test_disable_carry_forward_persists_auditable_reminder_suppression(
    monkeypatch,
) -> None:
    row = _persisted_statement_row(
        date(2026, 7, 3),
        due_date=date(2026, 7, 18),
        statement_balance=Decimal("282.00"),
    )

    repo = CreditCardStatementRepository(owner_user_id="user-1")
    _patch_statement_update_session(monkeypatch, row, repo)

    payload = await repo.update_carry_forward(
        account_id=str(row.account_id),
        statement_id=str(row.id),
        disabled=True,
        note="Handled outside Vestry",
        as_of=date(2026, 7, 20),
    )

    assert row.reminder_disposition == "user_suppressed"
    assert row.reminder_suppression_reason == "carry_forward_disabled"
    assert row.reminder_suppressed_by_actor == "user-1"
    assert row.reminder_disposition_updated_at == row.carry_forward_updated_at
    assert payload["reminder_state"] == "suppressed"
    assert payload["recommendation_allowed"] is False


@pytest.mark.asyncio
async def test_manual_close_persists_reminder_suppression_without_settling_debt(
    monkeypatch,
) -> None:
    row = _persisted_statement_row(
        date(2026, 8, 3),
        due_date=date(2026, 8, 18),
        statement_balance=Decimal("282.00"),
    )
    row.cycle_start_date = date(2026, 7, 3)
    row.status = "open"
    repo = CreditCardStatementRepository(owner_user_id="user-1")
    _patch_statement_update_session(monkeypatch, row, repo)

    payload = await repo.update_manual_close(
        account_id=str(row.account_id),
        statement_id=str(row.id),
        closed=True,
        close_date=date(2026, 7, 7),
        note="Close the cycle and stop reminders",
        as_of=date(2026, 7, 7),
    )

    assert row.statement_balance == Decimal("282.00")
    assert row.paid_amount == Decimal("0.00")
    assert row.reminder_disposition == "user_suppressed"
    assert row.reminder_suppression_reason == "manual_close"
    assert row.reminder_suppressed_by_actor == "user-1"
    assert payload["obligation_state"] == "unpaid"
    assert payload["reminder_state"] == "suppressed"
    assert payload["recommendation_allowed"] is False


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
        currency="USD",
    )
    expired = repo._statement_to_dict(
        row,
        is_open=False,
        as_of=date(2026, 8, 9),
        currency="USD",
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


def test_confirmed_statement_money_respects_iso_minor_units() -> None:
    repo = CreditCardStatementRepository()

    assert repo._money(Decimal("1.234"), currency="KWD", validate=True) == Decimal(
        "1.234"
    )
    assert repo._money(Decimal("1.2345"), currency="CLF", validate=True) == Decimal(
        "1.2345"
    )
    with pytest.raises(ValueError, match="JPY supports 0 minor units"):
        repo._money(Decimal("1.5"), currency="JPY", validate=True)

    with pytest.raises(ValueError, match="Minimum payment due cannot be negative"):
        CreditCardStatementRepository._validate_confirmed_statement_input(
            statement_balance=Decimal("100.00"),
            closing_date=date(2026, 7, 14),
            due_date=date(2026, 8, 8),
            minimum_payment_due=Decimal("-0.01"),
        )


@pytest.mark.parametrize("due_date", [date(2026, 7, 13), date(2026, 7, 14)])
def test_validate_confirmed_statement_input_rejects_due_not_after_closing(
    due_date: date,
) -> None:
    with pytest.raises(ValueError, match="due date must be after closing date"):
        CreditCardStatementRepository._validate_confirmed_statement_input(
            statement_balance=Decimal("100.00"),
            closing_date=date(2026, 7, 14),
            due_date=due_date,
            minimum_payment_due=Decimal("10.00"),
        )


def test_confirmed_statement_accepts_issuer_specific_short_due_window() -> None:
    CreditCardStatementRepository._validate_confirmed_statement_input(
        statement_balance=Decimal("100.00"),
        closing_date=date(2026, 7, 14),
        due_date=date(2026, 7, 15),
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


def test_is_stale_derived_preserves_closed_history_after_schedule_change() -> None:
    # A statement-day change is forward-effective. A cycle that already closed
    # remains an accounting snapshot even when its day no longer matches the
    # current schedule.
    repo = CreditCardStatementRepository()
    row = _persisted_statement_row(date(2026, 5, 12))
    current = {date(2026, 5, 16), date(2026, 4, 16)}
    assert repo._is_stale_derived(row, current, as_of=date(2026, 5, 31)) is False


def test_correction_preserves_signed_credit_when_statement_balance_is_zero() -> None:
    row = _persisted_statement_row(date(2026, 7, 30), due_date=date(2026, 8, 10))
    row.previous_balance = Decimal("100")
    row.balance_correction_amount = Decimal("200")
    # Clamping the amount payable to zero must not discard the 100 card credit.
    payload = CreditCardStatementRepository()._statement_to_dict(
        row,
        is_open=True,
        as_of=date(2026, 7, 20),
        currency="HKD",
    )
    assert payload["statement_balance"] == 0
    assert payload["cash_paid_amount"] == 0
    assert payload["statement_credit_amount"] == 0
    assert payload["remaining_due"] == 0
    assert payload["signed_remainder"] == Decimal("-100")


def test_is_stale_derived_prunes_only_superseded_open_cycle() -> None:
    repo = CreditCardStatementRepository()
    row = _persisted_statement_row(date(2026, 6, 12))
    current = {date(2026, 6, 16)}

    assert repo._is_stale_derived(row, current, as_of=date(2026, 5, 31)) is True


def test_stale_derived_preserves_projection_with_payment_history() -> None:
    repo = CreditCardStatementRepository()
    row = _persisted_statement_row(date(2026, 6, 12))

    assert (
        repo._is_stale_derived(
            row,
            {date(2026, 6, 16)},
            as_of=date(2026, 5, 31),
            has_payments=True,
        )
        is False
    )
    assert (
        repo._is_superseded_open_projection(
            row,
            {date(2026, 6, 16)},
            as_of=date(2026, 5, 31),
        )
        is True
    )


def test_is_stale_derived_keeps_current_cycle_row() -> None:
    repo = CreditCardStatementRepository()
    row = _persisted_statement_row(date(2026, 5, 16))
    current = {date(2026, 5, 16)}
    assert repo._is_stale_derived(row, current, as_of=date(2026, 5, 31)) is False


def test_is_stale_derived_keeps_confirmed_snapshot_even_when_orphaned() -> None:
    repo = CreditCardStatementRepository()
    row = _persisted_statement_row(
        date(2026, 5, 12), source="reconciled", is_confirmed=True
    )
    current = {date(2026, 5, 16)}
    assert repo._is_stale_derived(row, current, as_of=date(2026, 5, 31)) is False


def test_closed_statement_from_previous_schedule_becomes_forward_anchor() -> None:
    row = _persisted_statement_row(
        date(2026, 5, 16),
        due_date=date(2026, 6, 8),
    )
    profile = CreditCardProfileModel(statement_day=28, payment_due_day=25)

    assert (
        CreditCardStatementRepository._row_matches_profile_schedule(
            row,
            profile,
        )
        is False
    )


def test_latest_previous_schedule_row_is_selected_as_transition_anchor() -> None:
    newest_current = _persisted_statement_row(
        date(2026, 7, 28),
        due_date=date(2026, 8, 25),
    )
    last_previous = _persisted_statement_row(
        date(2026, 7, 16),
        due_date=date(2026, 8, 8),
    )
    older_previous = _persisted_statement_row(
        date(2026, 6, 16),
        due_date=date(2026, 7, 8),
    )
    profile = CreditCardProfileModel(statement_day=28, payment_due_day=25)

    anchor = CreditCardStatementRepository._select_schedule_anchor(
        [newest_current, last_previous, older_previous],
        profile,
    )

    assert anchor is last_previous


@pytest.mark.parametrize(
    "source,confirmed,is_open,expected_cash",
    [
        ("derived", False, True, "893.71"),
        ("derived", False, False, "893.71"),
        ("confirmed", True, True, "893.71"),
        ("confirmed", True, False, "893.71"),
    ],
)
async def test_payment_projection_refreshes_for_open_closed_and_confirmed_cycles(
    source,
    confirmed,
    is_open,
    expected_cash,
):
    from unittest.mock import AsyncMock, MagicMock

    account = SimpleNamespace(id=uuid.uuid4(), ledger_id=uuid.uuid4())
    row = CreditCardStatementModel(
        account_id=account.id,
        ledger_id=account.ledger_id,
        cycle_start_date=date(2026, 8, 19),
        closing_date=date(2026, 9, 19),
        due_date=date(2026, 10, 3),
        status="closed",
        source=source,
        is_confirmed=confirmed,
        cash_paid_amount=Decimal("0"),
        paid_amount=Decimal("0"),
        statement_balance=Decimal("1485.01"),
        manual_close_date=None,
    )
    draft = DraftStatement(
        cycle=CardCycle(row.cycle_start_date, row.closing_date, row.due_date),
        previous_balance=Decimal("1485.01"),
        new_charges=Decimal("0"),
        payments_credits=Decimal("893.71"),
        statement_balance=Decimal("1485.01"),
        minimum_payment_due=Decimal("0"),
        is_open=is_open,
        cash_payments=Decimal("893.71"),
        paid_amount=Decimal("893.71"),
    )
    result = MagicMock()
    result.scalars.return_value.first.return_value = row
    session = SimpleNamespace(execute=AsyncMock(return_value=result))
    await CreditCardStatementRepository()._upsert_statement(
        session,
        account,
        draft,
        date(2026, 9, 17),
    )
    assert row.cash_paid_amount == Decimal(expected_cash)
    if expected_cash != "0":
        assert row.status == ("open" if is_open else "partially_paid")
