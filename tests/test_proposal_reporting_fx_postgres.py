"""Approval commits ledger facts without depending on report-currency quotes."""

import os
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy import func, select

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.agents.ledger import tools
from vestry.automation.event_relay import AutomationEventRelay
from vestry.automation.events import AutomationDomainEvent
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    AutomationEventOutboxModel,
    CurrentTransactionModel,
    FxRateModel,
)
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.presentation.schemas.transactions import TransactionCreateResponse

card_case = _card_case

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_approve_100_cny_rows_without_reporting_fx_and_retry(
    card_case, monkeypatch
):
    c = card_case
    async with session_scope() as db:
        accounts = [
            AccountModel(
                ledger_id=c["ledger"],
                name=name,
                type="asset",
                currency="CNY",
                opening_balance=Decimal("0"),
                opening_balance_as_of=date(2025, 7, 1),
            )
            for name in ["CNY cash", "CNY bank"]
        ]
        db.add_all(accounts)
        await db.flush()
        source, destination = [str(account.id) for account in accounts]
    monkeypatch.setattr(tools.settings, "proposal_store_backend", "postgres")
    # This provider raises if any market-data method is used. Approval of CNY
    # postings between CNY accounts must not request a CNY/HKD reporting quote.
    service = tools.create_default_proposal_service(
        market_data_provider=c["transactions"]._market_data_provider
    )
    _, handlers = tools.create_ledger_proposal_tools(
        service, market_data_provider=c["transactions"]._market_data_provider
    )
    items = []
    for index in range(100):
        kind = "expense" if index < 81 else "income" if index < 92 else "transfer"
        item = {
            "type": kind,
            "amount": 10,
            "currency": "CNY",
            "description": f"Import row {index}",
            "date": f"2025-07-{4 + index % 11:02}",
            "source_account_id": source,
            "tags": ["Daily Expenses"] if kind == "expense" else [],
        }
        if kind == "transfer":
            item["destination_account_id"] = destination
        items.append(item)
    result = await handlers["propose_transactions"](
        {"items": items}, session_id="fx-approval-regression", actor=c["owner"]
    )
    group = result["proposal_group"]
    approved = await service.approve_all(
        group["group_id"], actor=c["owner"], expected_version=group["version"]
    )
    assert approved.status == "approved"
    assert len(approved.items) == 100
    for item in approved.items:
        receipt = TransactionCreateResponse.model_validate(
            item.execution_result, strict=False
        )
        assert receipt.success
        assert receipt.transaction.currency == "CNY"
        assert "amount_base" not in item.execution_result["transaction"]
    replay = await service.approve_all(
        group["group_id"], actor=c["owner"], expected_version=group["version"]
    )
    assert replay.version == approved.version
    async with session_scope() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(CurrentTransactionModel)
                .where(CurrentTransactionModel.ledger_id == c["ledger"])
            )
            == 100
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(FxRateModel)
                .where(FxRateModel.ledger_id == c["ledger"])
            )
            == 0
        )
        events = (
            await db.scalars(
                select(AutomationEventOutboxModel).where(
                    AutomationEventOutboxModel.ledger_id == c["ledger"]
                )
            )
        ).all()
        assert len(events) == 100
        assert all(
            event.payload["currency"] == "CNY"
            and "reporting_amount" not in event.payload
            for event in events
        )
        source_row = await db.get(AccountModel, UUID(source))
        assert source_row.currency == "CNY"

    event_row = events[0]
    event = AutomationDomainEvent(
        id=event_row.id,
        user_id=c["owner"],
        event_type=event_row.event_type,
        source_ref=event_row.source_ref,
        occurred_at=event_row.occurred_at,
        payload=event_row.payload,
    )
    provider = SimpleNamespace(get_historical_fx_pair_rates=AsyncMock(return_value={}))
    relay = AutomationEventRelay(
        service=SimpleNamespace(), market_data_provider=provider
    )
    with pytest.raises(MissingFxRatesError):
        await relay._reporting_event(event)
    provider.get_historical_fx_pair_rates.return_value = {
        date.fromisoformat(event.payload["date"]): 1.09
    }
    valued = await relay._reporting_event(event)
    assert valued.payload["reporting_currency"] == "HKD"
    assert valued.payload["reporting_amount"] == pytest.approx(10.9)
    assert valued.payload["amount"] == 10
    assert valued.payload["currency"] == "CNY"
    assert "reporting_amount" not in event.payload
