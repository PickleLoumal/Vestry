"""Exercise Chat's frozen-cycle checks against an isolated real ledger."""

import os
import uuid
from datetime import date
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from tests.test_credit_card_payment_postgres_integration import _delete_test_ledger
from vestry.application.services.credit_card_payment import (
    CreditCardPaymentService,
    CreditCardPaymentSnapshotConflictError,
)
from vestry.application.services.ledger_read_contract import (
    LedgerCardStatementHistoryReadResponse,
)
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.ledger.db import close_ledger_engine
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_chat_cycle_guard_and_payment_rollover_are_atomic(monkeypatch):
    today = date(2026, 10, 10)
    for module in ("account", "credit_card_statement"):
        monkeypatch.setattr(
            f"vestry.ledger.repositories.{module}.ledger_business_date", lambda: today
        )
    monkeypatch.setattr(
        "vestry.application.services.credit_card_payment.ledger_business_date",
        lambda: today,
    )
    monkeypatch.setattr(
        "vestry.application.services.transaction_write.ledger_business_date",
        lambda: today,
    )
    owner = str(uuid.uuid4())
    with ledger_owner_scope(owner):
        ledger = await LedgerRepository(owner_user_id=owner).ensure_primary_ledger()
        try:
            accounts = LedgerAccountRepository(
                owner_user_id=owner, market_data_provider=PROVIDER
            )
            card = await accounts.create_account(
                name="Cycle guard",
                currency_code="HKD",
                account_type="credit_card",
                opening_balance=Decimal("-100"),
                credit_card={"closing_date": "2026-10-14", "due_date": "2026-11-08"},
            )
            funding = await accounts.create_account(
                name="Funding", currency_code="HKD", opening_balance=Decimal("500")
            )
            today = date(2026, 10, 17)
            original = (date(2026, 10, 14), date(2026, 11, 8))
            for expected in (None, (date(2026, 9, 14), date(2026, 10, 8))):
                with pytest.raises(ValueError, match="cycle has changed"):
                    await accounts.update_account(
                        card["id"],
                        name="Must roll back",
                        credit_card={
                            "closing_date": "2026-10-15",
                            "due_date": "2026-11-09",
                        },
                        expected_credit_card_cycle=expected,
                    )
                current = await accounts.get_account_by_id(card["id"])
                assert current["name"] == "Cycle guard"
                assert current["credit_card"]["current_statement_date"] == "2026-10-14"
            await accounts.update_account(
                card["id"],
                credit_card={"closing_date": "2026-10-15", "due_date": "2026-11-09"},
                expected_credit_card_cycle=original,
            )
            with pytest.raises(ValueError, match="cycle has changed"):
                await accounts.update_account(
                    card["id"],
                    credit_card={
                        "closing_date": "2026-10-16",
                        "due_date": "2026-11-10",
                    },
                    expected_credit_card_cycle=original,
                )
            reads = LedgerReadService(market_data_provider=PROVIDER)
            monkeypatch.setattr(reads, "_today", lambda: today)
            history = LedgerCardStatementHistoryReadResponse.model_validate(
                await reads.card_statements(account_id=card["id"])
            )
            assert any(r.is_current for r in history.cards[0].statements)
            assert all(
                r.spending_progress is not None for r in history.cards[0].statements
            )
            captured = await reads.credit_card_payment_options(
                account_id=card["id"], as_of=today
            )
            payable = captured["cards"][0]["payable_statements"]
            assert len(payable) == 1
            old_statement_id = payable[0]["statement_id"]
            today = date(2026, 11, 16)
            # A monthly rollover invalidates both date edits and payment approvals.
            with pytest.raises(ValueError, match="cycle has changed"):
                await accounts.update_account(
                    card["id"],
                    credit_card={
                        "closing_date": "2026-10-16",
                        "due_date": "2026-11-10",
                    },
                    expected_credit_card_cycle=(date(2026, 10, 15), date(2026, 11, 9)),
                )
            payment = CreditCardPaymentService(
                owner_user_id=owner, market_data_provider=PROVIDER
            )
            with pytest.raises(
                CreditCardPaymentSnapshotConflictError, match="no longer available"
            ):
                await payment.pay_statement(
                    account_id=card["id"],
                    statement_id=old_statement_id,
                    funding_account_id=funding["id"],
                    mode="custom",
                    custom_amount=Decimal("10"),
                    expected_options_scope=captured["query_scope"],
                )
            unchanged = await accounts.get_account_by_id(funding["id"])
            assert unchanged["current_balance"] == Decimal("500")
            fresh = await reads.credit_card_payment_options(
                account_id=card["id"], as_of=today
            )
            current_id = fresh["cards"][0]["payable_statements"][0]["statement_id"]
            assert current_id != old_statement_id
            await payment.pay_statement(
                account_id=card["id"],
                statement_id=current_id,
                funding_account_id=funding["id"],
                mode="custom",
                custom_amount=Decimal("10"),
                expected_options_scope=fresh["query_scope"],
            )
            updated = await accounts.get_account_by_id(funding["id"])
            assert updated["current_balance"] == Decimal("490")
        finally:
            await _delete_test_ledger(ledger)
            await close_ledger_engine()
