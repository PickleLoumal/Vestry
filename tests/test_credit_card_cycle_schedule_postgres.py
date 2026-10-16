import os
import uuid
from datetime import date
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from tests.test_credit_card_payment_postgres_integration import _delete_test_ledger
from vestry.ledger.db import close_ledger_engine
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.services.credit_card_statements import CardCycle
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_cycle_edits_persist_and_propagate_without_rewriting_history(monkeypatch):
    today = date(2026, 10, 16)
    for module in ("account", "credit_card_statement"):
        monkeypatch.setattr(
            f"vestry.ledger.repositories.{module}.ledger_business_date", lambda: today
        )
    owner = str(uuid.uuid4())
    with ledger_owner_scope(owner):
        ledger = await LedgerRepository(owner_user_id=owner).ensure_primary_ledger()
        try:
            accounts = LedgerAccountRepository(
                owner_user_id=owner, market_data_provider=PROVIDER
            )
            statements = CreditCardStatementRepository(owner_user_id=owner)
            account = await accounts.create_account(
                name="Concrete dates",
                currency_code="HKD",
                account_type="credit_card",
                opening_balance=Decimal("-100"),
                credit_card={
                    "closing_date": "2026-10-19",
                    "due_date": "2026-11-03",
                    "credit_limit": 4000,
                },
            )
            account_id = account["id"]
            rows = await statements.list_statements(account_id)
            original_id = rows[0]["id"]
            original = CardCycle(
                date(2026, 9, 19), date(2026, 10, 19), date(2026, 11, 3)
            )
            edited = CardCycle(date(2026, 9, 19), date(2026, 10, 22), date(2026, 11, 9))
            rows = await statements.update_current_cycle(
                account_id,
                closing_date=edited.closing_date,
                due_date=edited.due_date,
                expected_closing_date=original.closing_date,
                expected_due_date=original.due_date,
            )
            assert rows[0]["id"] == original_id
            assert rows[0]["closing_date"] == "2026-10-22"
            assert rows[0]["due_date"] == "2026-11-09"
            with pytest.raises(ValueError, match="cycle has changed"):
                await statements.update_current_cycle(
                    account_id,
                    closing_date=edited.closing_date,
                    due_date=edited.due_date,
                    expected_closing_date=original.closing_date,
                    expected_due_date=original.due_date,
                )

            today = date(2026, 11, 1)
            next_cycle = CardCycle(
                date(2026, 10, 22), date(2026, 11, 22), date(2026, 12, 9)
            )
            rows = await statements.list_statements(account_id)
            assert rows[0]["closing_date"] == "2026-11-22"
            previous = rows[1]
            next_edit = CardCycle(
                date(2026, 10, 22), date(2026, 11, 25), date(2026, 12, 11)
            )
            await statements.update_current_cycle(
                account_id,
                closing_date=next_edit.closing_date,
                due_date=next_edit.due_date,
                expected_closing_date=next_cycle.closing_date,
                expected_due_date=next_cycle.due_date,
            )
            today = date(2026, 12, 1)
            rows = await statements.list_statements(account_id)
            assert rows[0]["cycle_start_date"] == "2026-11-25"
            assert rows[0]["closing_date"] == "2026-12-25"
            assert rows[0]["due_date"] == "2027-01-11"
            older = next(row for row in rows if row["id"] == original_id)
            for field in (
                "cycle_start_date",
                "closing_date",
                "due_date",
                "statement_balance",
            ):
                assert older[field] == previous[field]
            # Saving an unchanged February projection must retain January's
            # 31-day preference rather than turning future closes into day 28.
            today = date(2027, 1, 15)
            month_end = await accounts.create_account(
                name="Month end",
                currency_code="JPY",
                account_type="credit_card",
                credit_card={
                    "closing_date": "2027-01-31",
                    "due_date": "2027-02-15",
                },
            )
            today = date(2027, 3, 1)
            await accounts.update_account(
                month_end["id"],
                credit_card={
                    "closing_date": "2027-02-28",
                    "due_date": "2027-03-15",
                },
            )
            today = date(2027, 3, 1)
            month_rows = await statements.list_statements(month_end["id"])
            assert month_rows[0]["closing_date"] == "2027-03-31"
            assert month_rows[0]["due_date"] == "2027-04-15"
        finally:
            await _delete_test_ledger(ledger)
            await close_ledger_engine()


async def test_issued_statement_dates_are_editable_without_advancing_payment_month(
    monkeypatch,
):
    today = date(2026, 10, 16)
    for module in ("account", "credit_card_statement"):
        monkeypatch.setattr(
            f"vestry.ledger.repositories.{module}.ledger_business_date", lambda: today
        )
    owner = str(uuid.uuid4())
    with ledger_owner_scope(owner):
        ledger = await LedgerRepository(owner_user_id=owner).ensure_primary_ledger()
        try:
            accounts = LedgerAccountRepository(
                owner_user_id=owner, market_data_provider=PROVIDER
            )
            statements = CreditCardStatementRepository(owner_user_id=owner)
            card = await accounts.create_account(
                name="Issued statement",
                currency_code="HKD",
                account_type="credit_card",
                credit_card={"closing_date": "2026-10-14", "due_date": "2026-11-08"},
            )
            account_id = card["id"]
            card = await accounts.get_account_by_id(account_id)
            assert card["credit_card"]["current_statement_date"] == "2026-10-14"
            assert card["credit_card"]["current_payment_due_date"] == "2026-11-08"
            assert card["credit_card"]["next_statement_cycle_end"] == "2026-11-14"
            rows = await statements.list_statements(account_id)
            issued = next(r for r in rows if r["closing_date"] == "2026-10-14")
            # An already-issued statement can move within its period, while
            # preserving its identity. No artificial 'must include today' gate.
            from vestry.presentation.routers.accounts import (
                update_credit_card_current_cycle,
            )
            from vestry.presentation.schemas.accounts import (
                CreditCardCycleUpdateRequest,
            )

            response = await update_credit_card_current_cycle(
                account_id=account_id,
                statement_repo=statements,
                request=CreditCardCycleUpdateRequest.model_validate(
                    {
                        "closing_date": "2026-10-08",
                        "due_date": "2026-11-08",
                        "expected_closing_date": "2026-10-14",
                        "expected_due_date": "2026-11-08",
                    }
                ),
            )
            rows = [row.model_dump(mode="json") for row in response]
            revised = next(r for r in rows if r["id"] == issued["id"])
            assert revised["closing_date"] == "2026-10-08"
            assert revised["due_date"] == "2026-11-08"
            assert rows[0]["cycle_start_date"] == "2026-10-08"
            assert rows[0]["closing_date"] == "2026-11-08"
            assert rows[0]["due_date"] == "2026-12-08"
            next_id = rows[0]["id"]
            # The account-edit surface uses the same write path as the picker.
            await accounts.update_account(
                account_id,
                credit_card={
                    "closing_date": "2026-10-08",
                    "due_date": "2026-11-09",
                },
            )
            card = await accounts.get_account_by_id(account_id)
            assert card["credit_card"]["current_statement_date"] == "2026-10-08"
            assert card["credit_card"]["current_payment_due_date"] == "2026-11-09"
            rows = await statements.list_statements(account_id)
            assert rows[0]["id"] == next_id
            assert rows[0]["due_date"] == "2026-12-09"
            with pytest.raises(ValueError, match="preceding statement"):
                await statements.update_current_cycle(
                    account_id,
                    closing_date=date(2026, 9, 14),
                    due_date=date(2026, 11, 9),
                    expected_closing_date=date(2026, 10, 8),
                    expected_due_date=date(2026, 11, 9),
                )
            with pytest.raises(ValueError, match="due date must follow"):
                await statements.update_current_cycle(
                    account_id,
                    closing_date=date(2026, 10, 8),
                    due_date=date(2026, 10, 8),
                    expected_closing_date=date(2026, 10, 8),
                    expected_due_date=date(2026, 11, 9),
                )
            today = date(2026, 11, 16)
            card = await accounts.get_account_by_id(account_id)
            assert card["credit_card"]["current_statement_date"] == "2026-11-08"
            assert card["credit_card"]["current_payment_due_date"] == "2026-12-09"
            rows = await statements.list_statements(account_id)
            assert (
                next(r for r in rows if r["id"] == issued["id"])["due_date"]
                == "2026-11-09"
            )
        finally:
            await _delete_test_ledger(ledger)
            await close_ledger_engine()
