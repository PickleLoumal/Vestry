"""Write evidence follows the canonical result contract, not internal read state."""

from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.vql.test_domain_protocol import materialize
from vestry.application.services import vql_commands
from vestry.application.services.ledger_commands.context import command_request_scope
from vestry.attribution.anchors import result_anchor
from vestry.runtime.loop.execution import _compile_answer_for_delivery


@pytest.mark.parametrize("action", ["pay_statement", "statement_control"])
async def test_payment_receipt_does_not_republish_statement_activity(
    monkeypatch, action
):
    statement = {
        "id": "bill",
        "account_id": "card",
        "remaining_due": Decimal("0"),
        "settled_amount": Decimal("100"),
        "manually_closed": True,
        "manual_close_note": "Handled",
        "carry_forward_disabled": False,
        "activity_amounts": {f"transaction-{i}": i for i in range(2000)},
        "charge_transaction_ids": [f"transaction-{i}" for i in range(2000)],
    }
    transaction = {"id": "payment", "amount": Decimal("100"), "currency": "HKD"}
    result = (
        {"statement": statement, "transaction": transaction}
        if action == "pay_statement"
        else statement
    )
    monkeypatch.setattr(
        vql_commands.LedgerCommandExecutor,
        "payment_" + action,
        AsyncMock(return_value=result),
    )

    @asynccontextmanager
    async def scope():
        yield SimpleNamespace()

    monkeypatch.setattr(vql_commands, "session_scope", scope)
    parameters = {"account_id": "card", "statement_id": "bill"}
    parameters.update(
        {"mode": "full", "funding_account_id": "cash", "payment_date": "2026-11-06"}
        if action == "pay_statement"
        else {"action": "close"}
    )
    with command_request_scope(session_id="chat", actor="owner"):
        bundle = await vql_commands.build_command_executor(None).execute(
            {"commands": [{"domain": "payment", "action": action, "parameters": parameters}]}
        )
    data = bundle["sources"][0]["data"]
    captured = data["results"][0]["result"]
    assert (
        len(
            (captured["statement"] if action == "pay_statement" else captured)[
                "activity_amounts"
            ]
        )
        == 2000
    )
    assert len(bundle["items"]["written"]["rows"]) < 15
    assert all(
        "activity_amounts" not in field["source_locator"] for field in data["fields"]
    )
    snapshot, model = materialize(bundle)
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["written"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert "Handled" in answer.document.plain_text
    assert "100" in answer.document.plain_text
    assert "transaction-1999" not in answer.document.plain_text


async def test_installment_receipt_uses_contract_values_without_duplicate_schedule(
    monkeypatch,
):
    result = {
        "id": "plan",
        "name": "Laptop",
        "currency": "HKD",
        "frequency": "monthly",
        "remaining_principal": Decimal("1200"),
        "remaining_fee": Decimal("0"),
        "regular_payment_amount": Decimal("100"),
        "status": "active",
        "schedule_snapshot": {"periods": [{"amount": 100}] * 120},
        "schedule": [{"amount": 100}] * 120,
    }
    monkeypatch.setattr(
        vql_commands.LedgerCommandExecutor,
        "installment_create",
        AsyncMock(return_value=result),
    )

    @asynccontextmanager
    async def scope():
        yield SimpleNamespace()

    monkeypatch.setattr(vql_commands, "session_scope", scope)
    with command_request_scope(session_id="chat", actor="owner"):
        bundle = await vql_commands.build_command_executor(None).execute(
            {
                "commands": [
                    {
                        "domain": "installment",
                        "action": "create",
                        "parameters": {
                            "name": "Laptop",
                            "amount_basis": "principal_total",
                            "amount": 1200,
                            "currency": "HKD",
                            "frequency": "monthly",
                            "installments_total": 12,
                            "start_date": "2026-11-06",
                            "account_id": "card",
                        },
                    }
                ]
            }
        )
    assert len(bundle["items"]["written"]["rows"]) == 1
    data = bundle["sources"][0]["data"]
    assert data["results"][0]["result"]["schedule"] == result["schedule"]
    assert all("schedule" not in field["source_locator"] for field in data["fields"])
    snapshot, model = materialize(bundle)
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["written"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert "Laptop" in answer.document.plain_text
    assert "1,200.00 HKD" in answer.document.plain_text


def test_reconciliation_modes_share_duplicate_account_validation():
    from vestry.application.services.ledger_commands.approval_catalog import (
        resolve_proposal_command,
    )
    from vestry.application.services.ledger_commands.catalog import resolve_command

    row = {"account_id": "cash", "target_balance": 0, "date": "2026-11-06"}
    for definition in (
        resolve_command("account", "reconcile"),
        resolve_proposal_command("account", "reconcile"),
    ):
        with pytest.raises(ValueError, match="only once"):
            definition.parameters.model_validate({"items": [row, row]})


async def test_void_confirmation_publishes_without_internal_fields(monkeypatch):
    from tests.support.vql_publication import NativeRuntime
    from vestry.agents.guardian.agent import GuardianAgent

    transaction_id = "00000000-0000-4000-8000-000000000001"
    monkeypatch.setattr(
        vql_commands.LedgerCommandExecutor,
        "transaction_void",
        AsyncMock(
            return_value={
                "transaction_id": transaction_id,
                "voided": True,
                "description": "Hotel",
                "amount": Decimal("123.45"),
                "currency": "HKD",
            }
        ),
    )

    @asynccontextmanager
    async def scope():
        yield SimpleNamespace()

    monkeypatch.setattr(vql_commands, "session_scope", scope)
    runtime = NativeRuntime()
    with command_request_scope(session_id="chat", actor="owner"):
        receipt = await runtime.write(
            {
                "commands": [
                    {
                        "domain": "transaction",
                        "action": "void",
                        "parameters": {"transaction_id": transaction_id},
                    }
                ]
            },
            vql_commands.build_command_executor(None),
        )
    cells = {
        row["field"]["value"]: row["value"]
        for row in receipt["items"]["written"]["rows"]
    }
    amount = cells["result.amount"]["answer_token"]
    status = cells["result.voided"]["ref"]
    answer = _compile_answer_for_delivery(
        draft=f"已作废「Hotel」的 {amount} 支出。[cite:{status}]",
        snapshot=runtime.run.freeze(),
        visibility="user",
    )
    assert not GuardianAgent().validate(answer).issues
    assert "123.45 HKD" in answer.document.plain_text
    assert "true" not in answer.document.plain_text
    assert transaction_id not in answer.document.plain_text
