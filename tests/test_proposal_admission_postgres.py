import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import func, select

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.agents.ledger import tools
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, CategoryModel, CurrentTransactionModel

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.asyncio
async def test_parent_category_can_be_proposed_approved_and_kept_when_adding_children(
    card_case, monkeypatch
):
    c = card_case
    async with session_scope() as db:
        parent = CategoryModel(
            ledger_id=c["ledger"], name="Audit parent", type="expense"
        )
        db.add(parent)
        await db.flush()
        parent_id = str(parent.id)
        db.add(
            CategoryModel(
                ledger_id=c["ledger"],
                name="Audit child",
                type="expense",
                parent_id=parent.id,
            )
        )
    monkeypatch.setattr(tools.settings, "proposal_store_backend", "postgres")
    provider = c["transactions"]._market_data_provider
    service = tools.create_default_proposal_service(market_data_provider=provider)
    _, handlers = tools.create_ledger_proposal_tools(
        service, market_data_provider=provider
    )
    result = await handlers["propose_transactions"](
        {
            "items": [
                {
                    "type": "expense",
                    "amount": 10,
                    "currency": "HKD",
                    "description": "Audit parent category",
                    "date": "2026-10-03",
                    "source_account_id": c["cash"],
                    "category_id": parent_id,
                    "tags": ["Daily Expenses"],
                }
            ]
        },
        session_id="audit-category",
        actor=c["owner"],
    )
    group = result["proposal_group"]
    assert group["status"] == "pending"
    await service.approve_all(
        group["group_id"], actor=c["owner"], expected_version=group["version"]
    )
    async with session_scope() as db:
        db.add(
            CategoryModel(
                ledger_id=c["ledger"],
                name="Second child",
                type="expense",
                parent_id=UUID(parent_id),
            )
        )
    async with session_scope() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(CurrentTransactionModel)
                .where(CurrentTransactionModel.ledger_id == c["ledger"])
            )
            == 1
        )


@pytest.mark.asyncio
async def test_account_picker_needs_only_identities_without_reporting_fx(
    card_case, monkeypatch
):
    c = card_case
    async with session_scope() as db:
        db.add(
            AccountModel(
                ledger_id=c["ledger"],
                name="Audit CNY cash",
                type="asset",
                currency="CNY",
                opening_balance=Decimal("0"),
                opening_balance_as_of=date(2025, 7, 1),
            )
        )
    monkeypatch.setattr(
        "vestry.presentation.routers.transactions.get_market_data_engine",
        lambda: c["transactions"]._market_data_provider,
    )
    response = await c["http"].get("/transactions/accounts/all")
    assert response.status_code == 200, response.text
    accounts = response.json()["accounts"]
    assert any(
        a["name"] == "Audit CNY cash" and a["currency_code"] == "CNY" for a in accounts
    )
    assert all("current_balance" not in a for a in accounts)


@pytest.mark.asyncio
async def test_old_pending_group_remains_visible_and_approvable_in_postgres(card_case):
    from vestry.application.services.proposals import ProposalService
    from vestry.ledger.repositories.proposal_store import PostgresProposalStore

    store = PostgresProposalStore()

    async def execute(_payload):
        return {"ok": True}

    service = ProposalService(store=store, executors={"create_subscription": execute})
    past = datetime.now(UTC) - timedelta(days=30)
    group = await service.create_group(
        session_id="old-pending",
        actor=card_case["owner"],
        title="Pending",
        summary="",
        entries=[
            {"action_type": "create_subscription", "payload": {}, "summary": str(i)}
            for i in range(2)
        ],
        now=past,
    )
    # A stored timestamp from an older release must not remove a still-pending draft.
    from vestry.ledger.models import ProposalGroupORM

    async with session_scope() as db:
        row = await db.get(ProposalGroupORM, group.group_id)
        row.expires_at = past + timedelta(minutes=15)
    assert await service.get_pending_session_ids(
        ["old-pending"], actor=card_case["owner"]
    ) == {"old-pending"}
    assert (await service.get_session_summary("old-pending", actor=card_case["owner"]))[
        0
    ]["status"] == "pending"
    assert (
        await service.get_group_document(group.group_id, actor=card_case["owner"])
    ).status == "pending"

    partial = await service.approve_item(
        group.group_id,
        group.items[0].item_id,
        actor=card_case["owner"],
        expected_version=group.version,
    )
    assert partial.status == "pending"
    assert [item.status for item in partial.items] == ["approved", "pending"]
    assert await service.get_pending_session_ids(
        ["old-pending"], actor=card_case["owner"]
    ) == {"old-pending"}
    approved = await service.approve_all(
        group.group_id, actor=card_case["owner"], expected_version=partial.version
    )
    assert approved.status == "approved"
