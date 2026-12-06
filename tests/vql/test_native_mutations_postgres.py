"""Native VQL mutations execute real domain effects without proposal preparation."""

import os
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from tests.test_credit_card_lifecycle_postgres import PROVIDER, TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.application.services.ledger_commands.context import command_request_scope
from vestry.application.services.ledger_commands.service import LedgerCommandService
from vestry.application.services.vql_commands import build_command_executor
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.vql.observation_storage import observation_records

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.fixture
async def command(card_case, monkeypatch):
    prepare = AsyncMock(
        side_effect=AssertionError("Native command called proposal preparation")
    )
    monkeypatch.setattr(LedgerCommandService, "prepare_validated", prepare)
    executor = build_command_executor(PROVIDER)

    async def write(domain, action, parameters):
        with command_request_scope(
            session_id="native-command", actor=card_case["owner"]
        ):
            bundle = await executor.execute(
                {"commands": [{"domain": domain, "action": action, "parameters": parameters}]}
            )
        assert bundle["committed"]
        assert observation_records(bundle)
        data = bundle["sources"][0]["data"]
        return data["results"][0]["result"] if "results" in data else data

    yield write
    prepare.assert_not_awaited()


async def test_native_account_reconciliation_and_mutation(command, card_case):
    result = await command(
        "account",
        "reconcile",
        {
            "items": [
                {
                    "account_id": card_case["cash"],
                    "target_balance": "4321.50",
                    "date": TODAY.isoformat(),
                }
            ]
        },
    )
    assert Decimal(
        str(result["items"][0]["reconciliation"]["balance_after"])
    ) == Decimal("4321.50")
    row = await card_case["accounts"].get_account_by_id(card_case["cash"])
    assert Decimal(str(row["current_balance"])) == Decimal("4321.50")
    changed = await command(
        "account",
        "change",
        {
            "action": "update",
            "account_id": card_case["cash"],
            "fields": {"notes": "Native update"},
        },
    )
    assert changed["notes"] == "Native update"


async def test_native_goal_lifecycle_bind_transfer_rebind_archive(command, card_case):
    created = await command(
        "goal",
        "define",
        {
            "action": "create",
            "definition": {
                "title": "Native reserve",
                "effective_from": TODAY.isoformat(),
                "factors": [],
                "funding_plan": {"currency": "HKD", "target_amount": "1000"},
            },
        },
    )
    gid = created["id"]
    paused = await command("goal", "transition", {"goal_id": gid, "to_state": "paused"})
    assert paused["lifecycle_state"] == "paused"
    await command("goal", "transition", {"goal_id": gid, "to_state": "active"})
    bound = await command(
        "goal", "funding", {"action": "bind", "goal_id": gid, "funding_mode": "virtual"}
    )
    assert bound["funding"]["funding_mode"] == "virtual"
    transfer = await command(
        "goal",
        "transfer",
        {
            "action": "contribute",
            "goal_id": gid,
            "source_account_id": card_case["cash"],
            "amount": "100",
        },
    )
    assert Decimal(str(transfer["goal"]["funding"]["current_amount"])) == 100
    released = await command(
        "goal",
        "transfer",
        {
            "action": "release",
            "goal_id": gid,
            "destination_account_id": card_case["cash"],
            "amount": "100",
        },
    )
    assert Decimal(str(released["goal"]["funding"]["current_amount"])) == 0
    await command("goal", "funding", {"action": "unbind", "goal_id": gid})
    await command(
        "goal",
        "funding",
        {
            "action": "bind",
            "goal_id": gid,
            "funding_mode": "existing",
            "existing_account_id": card_case["cash"],
            "include_account_balance": False,
        },
    )
    rebound = await command(
        "goal",
        "funding",
        {
            "action": "rebind",
            "goal_id": gid,
            "funding_mode": "virtual",
            "funds_disposition": "return",
        },
    )
    assert rebound["funding"]["funding_mode"] == "virtual"
    await command("goal", "archive", {"goal_id": gid})
    repo = LedgerGoalRepository(market_data_provider=PROVIDER)
    final = await repo.get_by_id(gid)
    assert final["lifecycle_state"] == "archived"


async def test_native_category_subscription_and_transaction_changes(
    command, card_case, monkeypatch
):
    from types import SimpleNamespace

    from vestry.application.services.ledger_commands import execution

    monkeypatch.setattr(
        execution,
        "resolve_subscription_icon",
        AsyncMock(
            return_value=SimpleNamespace(icon_source=None, icon_key=None, icon_url=None)
        ),
    )
    category = (
        await command(
            "category",
            "insert",
            {"rows": [{"name": "Native recurring", "category_type": "expense"}]},
        )
    )["items"][0]
    changed = await command(
        "category",
        "change",
        {
            "changes": [
                {
                    "action": "update",
                    "category_id": category["id"],
                    "name": "Native expense",
                }
            ]
        },
    )
    assert changed["items"][0]["name"] == "Native expense"
    subscription = (
        await command(
            "subscription",
            "change",
            {
                "as_of": TODAY.isoformat(),
                "changes": [
                    {
                        "action": "create",
                        "name": "Native subscription",
                        "amount": "10",
                        "currency": "HKD",
                        "account_id": card_case["cash"],
                        "category_id": category["id"],
                        "tags": [],
                        "auto_post": False,
                        "schedule": {
                            "frequency": "monthly",
                            "subscription_date": TODAY.isoformat(),
                            "timezone": "Asia/Hong_Kong",
                        },
                    }
                ],
            },
        )
    )["items"][0]
    sid = subscription["id"]
    paused = await command(
        "subscription",
        "change",
        {
            "as_of": TODAY.isoformat(),
            "changes": [
                {
                    "action": "update",
                    "subscription_id": sid,
                    "active": False,
                    "patch": {"amount": "12"},
                }
            ],
        },
    )
    assert Decimal(str(paused["items"][0]["amount"])) == 12
    removed = await command(
        "subscription",
        "change",
        {
            "as_of": TODAY.isoformat(),
            "changes": [{"action": "delete", "subscription_id": sid}],
        },
    )
    assert removed["items"][0]["deleted"]
    txn = (
        await command(
            "transaction",
            "insert",
            {
                "rows": [
                    {
                        "type": "expense",
                        "tags": ["Daily Expenses"],
                        "amount": "10",
                        "date": TODAY.isoformat(),
                        "description": "Native transaction",
                        "source_account_id": card_case["cash"],
                        "category_id": category["id"],
                    }
                ]
            },
        )
    )["items"][0]
    revised = await command(
        "transaction",
        "revise",
        {
            "transaction_id": txn["transaction_id"],
            "patch": {"notes": "Preserved native note"},
        },
    )
    assert revised["transaction"]["notes"] == "Preserved native note"
    removed = await command(
        "transaction", "void", {"transaction_id": txn["transaction_id"]}
    )
    assert removed["voided"] is True
    assert removed["description"] == "Native transaction"
    assert Decimal(str(removed["amount"])) == 10
    assert removed["currency"] == "HKD"
    assert removed["journal_entry_id"] == revised["transaction"]["journal_entry_id"]
    repeated = await command("transaction", "void", {"transaction_id": txn["transaction_id"]})
    assert repeated == {"transaction_id": txn["transaction_id"], "voided": False}
    restored = await command(
        "transaction",
        "restore",
        {
            "transaction_id": txn["transaction_id"],
            "journal_entry_id": revised["transaction"]["journal_entry_id"],
        },
    )
    assert restored["transaction"]["id"] == txn["transaction_id"]
    assert restored["transaction"]["notes"] == "Preserved native note"
    assert (
        restored["transaction"]["journal_entry_id"]
        != revised["transaction"]["journal_entry_id"]
    )


async def test_native_budget_installment_and_card_payment(
    command, card_case, monkeypatch
):
    saved = await command(
        "budget",
        "plan",
        {
            "scope": "this_month",
            "month": "2026-09",
            "currency": "HKD",
            "total_amount": "1200",
        },
    )
    assert Decimal(str(saved["total_amount"])) == 1200
    installment = await command(
        "installment",
        "create",
        {
            "name": "Native installment",
            "amount_basis": "principal_total",
            "amount": 120,
            "fee_basis": "none",
            "currency": "HKD",
            "frequency": "monthly",
            "installments_total": 12,
            "start_date": "2026-10-21",
            "account_id": card_case["card"],
        },
    )
    assert installment

    def unexpected_snapshot_hash(**_kwargs):
        raise AssertionError("Immediate payment computed an approval snapshot hash")

    monkeypatch.setattr(
        "vestry.application.services.credit_card_payment.credit_card_payment_snapshot_fingerprint",
        unexpected_snapshot_hash,
    )
    paid = await command(
        "payment",
        "pay_statement",
        {
            "account_id": card_case["card"],
            "statement_id": card_case["statement"],
            "mode": "custom",
            "custom_amount": "100",
            "funding_account_id": card_case["cash"],
            "payment_date": TODAY.isoformat(),
        },
    )
    assert paid
    controlled = await command(
        "payment",
        "statement_control",
        {
            "account_id": card_case["card"],
            "statement_id": card_case["statement"],
            "action": "close",
        },
    )
    assert controlled["manually_closed"]


async def test_native_subscription_set_keeps_missing_update_atomic(command, card_case):
    from uuid import uuid4

    from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

    with pytest.raises(ValueError, match="Subscription not found"):
        await command("subscription", "change", {
            "as_of": TODAY.isoformat(), "changes": [
                {"action": "create", "name": "Rolled-back native set", "amount": "10",
                 "currency": "HKD", "account_id": card_case["cash"],
                 "category_id": None, "tags": [], "auto_post": False,
                 "schedule": {"frequency": "monthly", "subscription_date": TODAY.isoformat(),
                              "timezone": "Asia/Hong_Kong"}},
                {"action": "update", "subscription_id": str(uuid4()), "patch": {"amount": "20"}}
            ],
        })
    assert not await LedgerSubscriptionRepository(market_data_provider=PROVIDER).list(as_of=TODAY)
