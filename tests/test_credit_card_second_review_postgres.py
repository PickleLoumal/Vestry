"""Adversarial regressions for the second statement review; real PostgreSQL."""

import os
import uuid
from datetime import date
from decimal import Decimal as D
from itertools import pairwise

import pytest
from sqlalchemy import select

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.test_credit_card_lifecycle_postgres import TODAY
from vestry.agents.ledger.tools import create_ledger_proposal_tools
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.ledger.db import session_scope
from vestry.ledger.models import CreditCardProfileModel, CreditCardStatementModel
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository

pytest_plugins = ["tests.test_credit_card_lifecycle_postgres"]

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_cashflow_minimum_uses_live_projection_without_caches(card_case):
    c = card_case
    bank = await c["repo"].create_confirmed_statement(
        account_id=c["card"],
        statement_balance=D(1000),
        closing_date=date(2026, 9, 30),
        due_date=date(2026, 10, 8),
        minimum_payment_due=D(100),
        as_of=TODAY,
    )
    # A real credit lowers the debt but does not constitute a cash payment.
    await AccountReconciliationService(
        owner_user_id=c["owner"],
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    ).apply_balance_correction(
        account_id=c["card"],
        difference_amount="200",
        currency="HKD",
        trigger_source="manual",
        transaction_date=TODAY,
        idempotency_key=str(uuid.uuid4()),
    )
    await c["repo"].list_statements(c["card"], as_of=TODAY)
    analytics = LedgerAnalyticsRepository(
        owner_user_id=c["owner"],
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    async with session_scope() as db:
        projections = await analytics._debt_payment_projections(
            session=db,
            ledger_id=c["ledger"],
            start=TODAY,
            end=date(2026, 11, 3),
        )
        assert projections == [(D(100), "HKD", date(2026, 10, 8))]
        cached = await db.get(CreditCardStatementModel, uuid.UUID(bank["id"]))
        assert cached.confirmed_balance == 1000
        assert not hasattr(cached, "paid_amount")
    options = await LedgerReadService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).credit_card_payment_options(account_id=c["card"], as_of=TODAY)
    _, handlers = create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    proposal = await handlers["propose_credit_card_payment"](
        {
            "account_id": c["card"],
            "statement_id": bank["id"],
            "as_of": TODAY.isoformat(),
            "scope_fingerprint": options["scope_fingerprint"],
            "mode": "minimum",
            "funding_account_id": c["cash"],
            "payment_date": TODAY.isoformat(),
        },
        session_id="minimum-payment-regression",
        actor=c["owner"],
    )
    revision = proposal["proposal_group"]["items"][0]["current_revision"]
    assert D(revision["payload"]["approved_payment_amount"]) == 100
    preview = await c["payment"].preview_payment(
        account_id=c["card"],
        statement_id=bank["id"],
        mode="minimum",
        funding_account_id=c["cash"],
    )
    assert D(preview["payment_amount"]) == 100
    result = await c["payment"].pay_statement(
        account_id=c["card"],
        statement_id=bank["id"],
        mode="minimum",
        funding_account_id=c["cash"],
        payment_date=TODAY,
        idempotency_key=str(uuid.uuid4()),
    )
    assert result["statement"]["cash_paid_amount"] == 100
    assert result["statement"]["paid_amount"] == 300
    assert result["statement"]["minimum_remaining_due"] == 0


async def test_later_debt_adjustment_does_not_unpay_a_settled_statement(card_case):
    c = card_case
    old = await c["repo"].create_confirmed_statement(
        account_id=c["card"],
        statement_balance=D(1000),
        closing_date=date(2026, 9, 30),
        due_date=date(2026, 10, 8),
        minimum_payment_due=D(100),
        as_of=TODAY,
    )
    await c["payment"].pay_statement(
        account_id=c["card"],
        statement_id=old["id"],
        funding_account_id=c["cash"],
        mode="full",
        payment_date=TODAY,
        idempotency_key=str(uuid.uuid4()),
    )
    await AccountReconciliationService(
        owner_user_id=c["owner"],
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    ).apply_balance_correction(
        account_id=c["card"],
        difference_amount="-200",
        currency="HKD",
        trigger_source="manual",
        transaction_date=TODAY,
        idempotency_key=str(uuid.uuid4()),
    )
    await c["repo"].update_carry_forward(
        account_id=c["card"], statement_id=old["id"], disabled=True, as_of=TODAY
    )
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    issued = next(r for r in rows if r["id"] == old["id"])
    assert issued["paid_amount"] == 1000
    assert issued["remaining_due"] == 0
    assert rows[0]["remaining_due"] == rows[0]["planned_payment_amount"] == 200


async def test_calendar_change_preserves_carry_history_and_restore(card_case):
    c = card_case
    await c["accounts"].update_account(c["card"], credit_card={"statement_day": 28})
    older = (await c["repo"].list_statements(c["card"], as_of=TODAY))[-1]
    assert older["closing_date"] == "2026-09-28"
    await c["repo"].update_carry_forward(
        account_id=c["card"],
        statement_id=older["id"],
        disabled=True,
        note="User decision",
        as_of=TODAY,
    )
    await c["accounts"].update_account(c["card"], credit_card={"statement_day": 14})
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    retained = next(r for r in rows if r["id"] == older["id"])
    assert retained["carry_forward_disabled"]
    restored = await c["repo"].update_carry_forward(
        account_id=c["card"], statement_id=older["id"], disabled=False, as_of=TODAY
    )
    assert restored["id"] == older["id"]
    assert restored["carry_forward_updated_at"] is not None
    assert not restored["carry_forward_disabled"]
    assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
        "remaining_due"
    ] == 1000


async def test_confirmed_boundary_and_manually_closed_forecast_are_contiguous(
    card_case,
):
    c = card_case
    bank = await c["repo"].create_confirmed_statement(
        account_id=c["card"],
        statement_balance=D(1000),
        closing_date=date(2026, 9, 24),
        due_date=date(2026, 10, 8),
        minimum_payment_due=D(100),
        as_of=TODAY,
    )
    forecast = (await c["repo"].list_statements(c["card"], as_of=TODAY))[0]
    await c["repo"].update_manual_close(
        account_id=c["card"], statement_id=forecast["id"], closed=True, as_of=TODAY
    )
    for day in (6, 28, 14, 6):
        await c["accounts"].update_account(
            c["card"], credit_card={"statement_day": day}
        )
        rows = list(reversed(await c["repo"].list_statements(c["card"], as_of=TODAY)))
        for left, right in pairwise(rows):
            assert right["cycle_start_date"] == left["closing_date"]
        assert (
            next(r for r in rows if r["id"] == bank["id"])["closing_date"]
            == "2026-09-24"
        )
        assert next(r for r in rows if r["id"] == forecast["id"])["manually_closed"]
    reopened = await c["repo"].update_manual_close(
        account_id=c["card"], statement_id=forecast["id"], closed=False, as_of=TODAY
    )
    assert not reopened["manually_closed"]
    assert reopened["remaining_due"] == 1000


async def test_missing_calendar_can_still_read_derived_history(card_case):
    c = card_case
    await c["repo"].list_statements(c["card"], as_of=date(2026, 11, 20))
    async with session_scope() as db:
        profile = await db.scalar(
            select(CreditCardProfileModel).where(
                CreditCardProfileModel.account_id == uuid.UUID(c["card"])
            )
        )
        profile.statement_day = None
        profile.payment_due_day = None
    rows = await c["repo"].list_statements(c["card"], as_of=date(2026, 11, 20))
    assert rows
    assert all(r["remaining_due"] == 1000 for r in rows)


async def test_stale_summary_read_cannot_rewrite_new_calendar(card_case):
    from sqlalchemy.orm import selectinload

    from vestry.ledger.models import AccountModel, CreditCardStatementModel

    c = card_case
    async with session_scope() as stale_session:
        stale_account = await stale_session.scalar(
            select(AccountModel)
            .options(selectinload(AccountModel.credit_card_profile))
            .where(AccountModel.id == uuid.UUID(c["card"]))
        )
        assert stale_account.credit_card_profile.statement_day == 14
        await c["accounts"].update_account(c["card"], credit_card={"statement_day": 6})
        await c["repo"].list_statements(c["card"], as_of=TODAY)
        await c["repo"].project_statements(stale_session, stale_account, TODAY)
    async with session_scope() as db:
        row = await db.get(CreditCardStatementModel, uuid.UUID(c["statement"]))
        assert row.closing_date == date(2026, 10, 6)


@pytest.mark.parametrize("day", [6, 28, 31, 14])
async def test_paid_boundary_moves_once_with_calendar_and_returns_on_restore(
    card_case, day
):
    c = card_case
    payment = await c["payment"].pay_statement(
        account_id=c["card"],
        statement_id=c["statement"],
        funding_account_id=c["cash"],
        mode="custom",
        custom_amount=D(200),
        payment_date=date(2026, 10, 1),
        idempotency_key=str(uuid.uuid4()),
    )
    payment_id = payment["transaction"]["id"]
    # Materialize two closed snapshots before moving the boundary over the payment.
    check_date = date(2026, 11, 20)
    initial = await c["repo"].list_statements(c["card"], as_of=check_date)
    for statement_day in (day, 1, 14):
        await c["accounts"].update_account(
            c["card"], credit_card={"statement_day": statement_day}
        )
        rows = await c["repo"].list_statements(c["card"], as_of=check_date)
        owners = [r for r in rows if payment_id in r["credit_transaction_ids"]]
        assert len(owners) == 1
        assert owners[0]["id"] == c["statement"]
        assert owners[0]["credit_activity_total"] == 200
        assert sum(r["cycle_cash_payments"] for r in rows) == 200
        for row in rows:
            cash_after = D(200) if row["closing_date"] < "2026-10-01" else D(0)
            assert row["cash_paid_amount"] == cash_after
            assert row["paid_amount"] == min(
                max(row["statement_balance"], 0), cash_after
            )
            assert 0 <= row["excluded_carry_amount"] <= row["remaining_due"]
        assert rows[0]["remaining_due"] == 800
        active = next(r for r in rows if r["id"] == c["statement"])
        for closed in (True, False):
            result = await c["repo"].update_manual_close(
                account_id=c["card"],
                statement_id=active["id"],
                closed=closed,
                as_of=check_date,
            )
            assert result["paid_amount"] == active["paid_amount"]
            assert result["remaining_due"] == active["remaining_due"]
    final = await c["repo"].list_statements(c["card"], as_of=check_date)
    original = next(r for r in initial if r["id"] == c["statement"])
    restored = next(r for r in final if r["id"] == c["statement"])
    for field in (
        "closing_date",
        "paid_amount",
        "cash_paid_amount",
        "statement_balance",
        "remaining_due",
    ):
        assert restored[field] == original[field]
