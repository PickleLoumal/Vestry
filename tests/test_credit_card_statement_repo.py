from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import vestry.ledger.repositories.credit_card_statement as statement_repository_module
from vestry.ledger.models import CreditCardStatementModel
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.services.credit_card_statements import CardCycle, DraftStatement


def _record(closing_date=date(2026, 5, 16), *, due_date=None):
    return CreditCardStatementModel(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        cycle_start_date=date(2026, 4, 16),
        closing_date=closing_date,
        due_date=due_date or date(2026, 6, 8),
    )


def _draft(row, **changes):
    return replace(
        DraftStatement(
            cycle=CardCycle(row.cycle_start_date, row.closing_date, row.due_date),
            previous_balance=Decimal("1000"),
            new_charges=Decimal("500"),
            payments_credits=Decimal("0"),
            statement_balance=Decimal("1500"),
            minimum_payment_due=Decimal("400"),
            is_open=False,
            paid_amount=Decimal("500"),
            settlement_cash_payments=Decimal("500"),
            statement_credits=Decimal("50"),
        ),
        **changes,
    )


def _timeline_draft(
    closing_date, *, due_date=None, statement_balance=Decimal(0), paid_amount=Decimal(0)
):
    return _draft(
        _record(closing_date, due_date=due_date),
        statement_balance=statement_balance,
        paid_amount=paid_amount,
    )


@pytest.mark.parametrize("confirmed", [False, True])
async def test_identity_write_never_saves_projected_money(confirmed):
    row = _record()
    row.confirmed_balance = Decimal(1500) if confirmed else None
    row.confirmed_previous_balance = Decimal(900) if confirmed else None
    row.updated_at = datetime(2026, 5, 1)
    before = dict(row.__dict__)
    result = MagicMock()
    result.scalars.return_value.first.return_value = row
    session = SimpleNamespace(execute=AsyncMock(return_value=result))
    draft = _draft(row, paid_amount=Decimal(1200), statement_balance=Decimal(3000))
    actual = await CreditCardStatementRepository()._ensure_statement_record(
        session, SimpleNamespace(id=row.account_id), draft
    )
    assert actual is row
    assert row.__dict__ == before
    assert not hasattr(row, "paid_amount")
    payload = CreditCardStatementRepository()._statement_to_dict(
        row, activity=draft, is_open=False, as_of=date(2026, 5, 20), currency="HKD"
    )
    assert payload["paid_amount"] == 1200
    assert payload["remaining_due"] == 1800
    assert payload["previous_balance"] == (900 if confirmed else 1000)


async def test_new_statement_record_contains_identity_not_a_money_cache():
    result = MagicMock()
    result.scalars.return_value.first.return_value = None
    session = SimpleNamespace(execute=AsyncMock(return_value=result), add=MagicMock())
    account = SimpleNamespace(id=uuid.uuid4(), ledger_id=uuid.uuid4())
    draft = _draft(_record())
    row = await CreditCardStatementRepository()._ensure_statement_record(
        session, account, draft
    )
    session.add.assert_called_once_with(row)
    assert row.account_id == account.id
    assert row.closing_date == draft.cycle.closing_date
    assert not hasattr(row, "statement_balance")


@pytest.mark.parametrize(
    "as_of,status,is_open",
    [
        (date(2026, 5, 1), "open", True),
        (date(2026, 5, 20), "partially_paid", False),
        (date(2026, 6, 20), "overdue", False),
    ],
)
def test_serialization_uses_projection_and_preserves_controls(as_of, status, is_open):
    row = _record()
    row.manual_close_date = date(2026, 5, 1)
    row.carry_forward_disabled = True
    payload = CreditCardStatementRepository()._statement_to_dict(
        row, activity=_draft(row), is_open=is_open, as_of=as_of, currency="HKD"
    )
    assert payload["id"] == str(row.id)
    assert payload["statement_balance"] == 1500
    assert payload["paid_amount"] == payload["cash_paid_amount"] == 500
    assert payload["remaining_due"] == 1000
    assert payload["payment_progress_label"] == "33% paid"
    assert payload["carry_forward_disabled"] and payload["manually_closed"]
    assert payload["status"] == status
    assert payload["is_open"] is is_open


def test_negative_projected_balance_is_card_credit():
    row = _record()
    payload = CreditCardStatementRepository()._statement_to_dict(
        row,
        activity=_draft(row, statement_balance=Decimal(-100), paid_amount=Decimal(0)),
        is_open=False,
        as_of=date(2026, 5, 20),
        currency="HKD",
    )
    assert payload["statement_balance"] == -100
    assert payload["closing_balance_display"] == 100
    assert payload["remaining_due"] == 0


@pytest.mark.parametrize("as_of", [date(2026, 7, 7), date(2026, 10, 5)])
async def test_manual_close_and_restore_preserve_projection(monkeypatch, as_of):
    row = _record(date(2026, 8, 3), due_date=date(2026, 8, 18))
    row.cycle_start_date = date(2026, 7, 3)
    draft = _draft(row, statement_balance=Decimal(282), paid_amount=Decimal(0))
    repo = CreditCardStatementRepository(owner_user_id="user-1")
    _patch_statement_update_session(monkeypatch, row, repo, draft)
    for closed in (True, False, True):
        payload = await repo.update_manual_close(
            account_id=str(row.account_id),
            statement_id=str(row.id),
            closed=closed,
            close_date=as_of,
            as_of=as_of,
        )
        assert payload["statement_balance"] == 282
        assert payload["paid_amount"] == 0
        assert payload["manually_closed"] is closed
        assert payload["closing_date"] == "2026-08-03"
        assert payload["cycle_state"] == (
            "open" if as_of < row.closing_date else "naturally_closed"
        )


def test_manual_close_rejects_future_and_pre_cycle_dates():
    row = _record()
    for invalid in (date(2026, 4, 15), date(2026, 8, 9)):
        with pytest.raises(ValueError):
            CreditCardStatementRepository._validate_manual_close_date(
                row.cycle_start_date, invalid, as_of=date(2026, 8, 8)
            )
    CreditCardStatementRepository._validate_manual_close_date(
        row.cycle_start_date, date(2026, 8, 8), as_of=date(2026, 8, 8)
    )


def _patch_statement_update_session(monkeypatch, row, repo, draft) -> None:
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

    async def list_in_session(_session, _account, today):
        return [
            repo._statement_to_dict(
                row,
                activity=draft,
                is_open=row.closing_date > today,
                as_of=today,
                currency="CNY",
            )
        ]

    monkeypatch.setattr(
        repo,
        "project_statements",
        AsyncMock(return_value=[replace(draft, statement_id=str(row.id))]),
    )
    monkeypatch.setattr(repo, "_list_in_session", list_in_session)
    monkeypatch.setattr(statement_repository_module, "session_scope", Scope)
    monkeypatch.setattr(repo, "_load_credit_card_account", load_account)


async def test_statement_flows_use_card_posting_amount_and_currency() -> None:
    class Result:
        def all(self):
            return [
                SimpleNamespace(
                    transaction_id="test-transaction",
                    record_kind=None,
                    settlement_closing_date=None,
                    payment_statement_id=None,
                    date=date(2026, 4, 20),
                    amount_signed=Decimal("384.25"),
                    currency="HKD",
                    entry_kind="transfer",
                    source_type="installment",
                )
            ]

    class Session:
        async def execute(self, _statement):
            return Result()

    account = SimpleNamespace(id=uuid.uuid4(), ledger_id=uuid.uuid4(), currency="HKD")
    flows = await CreditCardStatementRepository()._flows_for_account(
        Session(),
        account=account,
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 30),
    )

    assert flows == [
        {
            "transaction_id": "test-transaction",
            "record_kind": None,
            "settlement_closing_date": None,
            "payment_statement_id": None,
            "date": date(2026, 4, 20),
            "card_amount_signed": Decimal("384.25"),
            "card_currency": "HKD",
            "entry_kind": "transfer",
            "source_type": "installment",
        }
    ]


def test_row_is_open_tracks_closing_date_against_as_of() -> None:
    repo = CreditCardStatementRepository()
    open_row = _record(date(2026, 6, 16))
    closed_row = _record(date(2026, 5, 16))
    on_closing = _record(date(2026, 5, 31))
    manually_closed = _record(date(2026, 6, 16))
    manually_closed.manual_close_date = date(2026, 5, 20)
    as_of = date(2026, 5, 31)
    assert repo._row_is_open(open_row, as_of) is True
    assert repo._row_is_open(closed_row, as_of) is False
    # closing_date == as_of means the cycle has closed (matches draft is_open).
    assert repo._row_is_open(on_closing, as_of) is False
    assert repo._row_is_open(manually_closed, as_of) is True


def test_overdue_statement_can_end_and_restore_reminders() -> None:
    row = _record(date(2026, 4, 1), due_date=date(2026, 4, 8))
    CreditCardStatementRepository._validate_manual_close_date(
        row.cycle_start_date, date(2026, 7, 14), as_of=date(2026, 7, 14)
    )


def test_confirmed_credit_balance_requires_no_minimum() -> None:
    CreditCardStatementRepository._validate_confirmed_statement_input(
        statement_balance=Decimal("-100"),
        closing_date=date(2026, 7, 14),
        due_date=date(2026, 8, 8),
        minimum_payment_due=Decimal("0"),
    )
    with pytest.raises(ValueError, match="Minimum payment due cannot exceed"):
        CreditCardStatementRepository._validate_confirmed_statement_input(
            statement_balance=Decimal("-100"),
            closing_date=date(2026, 7, 14),
            due_date=date(2026, 8, 8),
            minimum_payment_due=Decimal("1"),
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
        _timeline_draft(date(2026, 6, 14), due_date=date(2026, 7, 8)),
        _timeline_draft(date(2026, 5, 14), due_date=date(2026, 6, 8)),
        _timeline_draft(date(2026, 4, 14), due_date=date(2026, 5, 8)),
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
        _timeline_draft(
            date(2026, 6, 14),
            due_date=date(2026, 7, 8),
            statement_balance=Decimal("950.84"),
        ),
        _timeline_draft(
            date(2026, 5, 14),
            due_date=date(2026, 6, 8),
            statement_balance=Decimal("2524.38"),
            paid_amount=Decimal("2524.38"),
        ),
        _timeline_draft(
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
        _timeline_draft(
            date(2026, 6, 14),
            due_date=date(2026, 7, 8),
            statement_balance=Decimal("950.84"),
        ),
        _timeline_draft(
            date(2026, 5, 14),
            due_date=date(2026, 6, 8),
            statement_balance=Decimal("2524.38"),
            paid_amount=Decimal("1000.00"),
        ),
        _timeline_draft(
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
    assert repo._status_for_draft(draft, date(2026, 5, 31), currency="HKD") == "open"


def test_status_for_draft_closed_cycle_delegates_to_derived() -> None:
    repo = CreditCardStatementRepository()
    draft = _closed_status_draft(Decimal("1000.00"), Decimal("0.00"))
    assert repo._status_for_draft(draft, date(2026, 5, 20), currency="HKD") == "unpaid"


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
    assert repo._status_for_draft(draft, date(2026, 5, 20), currency="HKD") == "paid"


def test_derived_status_unpaid_when_nothing_paid_before_due() -> None:
    repo = CreditCardStatementRepository()
    draft = _closed_status_draft(Decimal("1000.00"), Decimal("0.00"))
    assert repo._status_for_draft(draft, date(2026, 5, 20), currency="HKD") == "unpaid"


def test_derived_status_partially_paid_before_due() -> None:
    repo = CreditCardStatementRepository()
    draft = _closed_status_draft(Decimal("1000.00"), Decimal("400.00"))
    assert (
        repo._status_for_draft(draft, date(2026, 5, 20), currency="HKD")
        == "partially_paid"
    )


def test_derived_status_overdue_when_past_due_with_remaining() -> None:
    repo = CreditCardStatementRepository()
    draft = _closed_status_draft(
        Decimal("1000.00"), Decimal("400.00"), due_date=date(2026, 6, 8)
    )
    assert repo._status_for_draft(draft, date(2026, 6, 9), currency="HKD") == "overdue"


def test_is_stale_derived_prunes_replaced_generated_history() -> None:
    # A statement-day change is forward-effective. A cycle that already closed
    # remains an accounting snapshot even when its day no longer matches the
    # current schedule.
    repo = CreditCardStatementRepository()
    row = _record(date(2026, 5, 12))
    current = {date(2026, 5, 16), date(2026, 4, 16)}
    assert repo._is_stale_derived(row, current) is True


def test_is_stale_derived_prunes_only_superseded_open_cycle() -> None:
    repo = CreditCardStatementRepository()
    row = _record(date(2026, 6, 12))
    current = {date(2026, 6, 16)}

    assert repo._is_stale_derived(row, current) is True


def test_stale_derived_preserves_projection_with_payment_history() -> None:
    repo = CreditCardStatementRepository()
    row = _record(date(2026, 6, 12))

    assert (
        repo._is_stale_derived(
            row,
            {date(2026, 6, 16)},
            has_payments=True,
        )
        is False
    )
    assert (
        repo._is_stale_derived(
            row,
            {date(2026, 6, 16)},
        )
        is True
    )


def test_is_stale_derived_keeps_current_cycle_row() -> None:
    repo = CreditCardStatementRepository()
    row = _record(date(2026, 5, 16))
    current = {date(2026, 5, 16)}
    assert repo._is_stale_derived(row, current) is False


def test_is_stale_derived_keeps_confirmed_snapshot_even_when_orphaned() -> None:
    repo = CreditCardStatementRepository()
    row = _record(date(2026, 5, 12))
    row.confirmed_balance = Decimal("100")
    current = {date(2026, 5, 16)}
    assert repo._is_stale_derived(row, current) is False


@pytest.mark.parametrize("is_open", [True, False])
def test_cycle_progress_extends_charges_to_due_date_without_changing_statement_debt(
    is_open,
):
    row = _record()
    as_of = date(2026, 5, 2) if is_open else date(2026, 5, 16)
    daily = (Decimal(10),) * 16 + (Decimal(100),)
    if not is_open:
        daily += (Decimal(0),) * 14
    draft = _draft(
        row,
        new_charges=Decimal(260),
        daily_charges=daily,
        daily_payments=(Decimal(0), Decimal("100.25"), Decimal("200.50")),
        daily_statement_balances=(None, Decimal("1200.25"), Decimal("1500")),
        is_open=is_open,
    )
    payload = CreditCardStatementRepository()._statement_to_dict(
        row,
        activity=draft,
        is_open=is_open,
        as_of=as_of,
        currency="HKD",
        credit_limit=Decimal(350),
    )
    progress = payload["spending_progress"]
    assert progress["cumulative_spend"][-1] == 260
    assert progress["period_day_count"] == 54
    assert progress["credit_limit"] == 350
    assert progress["daily_payments"] == [0, 100.25, 200.5]
    assert progress["cumulative_payments"] == [0, 100.25, 300.75]
    assert progress["daily_statement_balances"] == [None, 1200.25, 1500]
    # Repayment, prior debt, and issuer confirmations do not become cycle charges.
    assert payload["statement_balance"] == 1500
    if is_open:
        assert progress["projected_due_date_amount"] == 630
        assert progress["projected_cumulative_spend"][-1] == 630
        assert progress["exhaustion_date"] == "2026-05-11"
        assert progress["daily_average_amount"] == 15.29
    else:
        assert progress["closing_day"] == 31
        assert progress["projected_due_date_amount"] == 452.9
        assert len(progress["projected_cumulative_spend"]) == 23
        assert progress["projected_cumulative_spend"][-1] == 452.9


def test_first_cycle_day_has_actuals_but_no_guessed_projection_or_limit():
    row = _record()
    draft = _draft(
        row, new_charges=Decimal(20), daily_charges=(Decimal(20),), is_open=True
    )
    payload = CreditCardStatementRepository()._statement_to_dict(
        row,
        activity=draft,
        is_open=True,
        as_of=row.cycle_start_date,
        currency="HKD",
    )
    progress = payload["spending_progress"]
    assert progress["daily_spend"] == [20]
    assert progress["projected_due_date_amount"] is None
    assert progress["credit_limit"] is None
    assert progress["exhaustion_day"] is None
