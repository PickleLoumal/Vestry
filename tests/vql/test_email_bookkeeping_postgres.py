"""One bank notice through readable Gmail, native VQL and both write modes."""

import os
from decimal import Decimal
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from tests.plugins.test_gmail import auth_fixture, email_raw
from tests.support.vql_commands import command_harness
from tests.support.vql_publication import NativeRuntime
from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.application.services.ledger_commands import service as command_service
from vestry.application.services.vql import build_domain_engine
from vestry.application.services.vql_commands import build_command_executor
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, CurrentTransactionModel
from vestry.orchestrator.tools.vql import make_vql_read_tools
from vestry.plugins.gmail.service import GmailService

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize("mode", ["manual", "unlimited"])
async def test_one_notification_one_lunch(card_case, tmp_path, monkeypatch, mode):
    paths = []

    def google(request):
        paths.append(request.url.path)
        if request.url.path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "lunch-notice"}]})
        assert request.url.path.endswith("/messages/lunch-notice")
        return httpx.Response(
            200, json=email_raw("lunch-notice", text="HKD 72.00 on card 1234")
        )

    mail = GmailService(auth_fixture(tmp_path, google), "owner", "lunch", None)
    found = await mail.execute(
        "search_emails", {"query": "from:issuer@example.test", "max_results": 1}
    )
    result = await mail.execute(
        "read_email", {"message_id": found["messages"][0]["id"]}
    )
    (message,) = result["messages"]
    (body,) = message["body"]
    currency, amount, _, _, last4 = body["text"].split()
    assert len(paths) == 3  # list, search metadata, then selected full body

    async with session_scope() as db:
        card = await db.get(AccountModel, UUID(card_case["card"]))
        cash = await db.get(AccountModel, UUID(card_case["cash"]))
        cash.currency = "USD"
        card.card_last4 = cash.card_last4 = last4
    provider = card_case["transactions"]._market_data_provider
    engine = build_domain_engine(provider)
    query_tool, _ = make_vql_read_tools(engine, None)
    query_args = {
        "domain": "account",
        "where": [
            {"field": "card_last4", "value": last4},
            {"field": "currency_code", "value": currency},
        ],
        "columns": ["id", "currency_code"],
    }
    prepared = query_tool.runtime.prepare_arguments(
        query_args, NativeRuntime(engine).context
    )
    result = await query_tool.handler(prepared.handler_arguments)
    output = query_tool.results.model_projector(result)
    (row,) = output["items"]["selected"]["rows"]
    match = {key: cell["value"] for key, cell in row.items()}
    assert match["id"] == card_case["card"] and match["currency_code"] == currency
    command = {
        "domain": "transaction",
        "action": "insert",
        "parameters": {
            "rows": [
                {
                    "type": "expense",
                    "description": "秋田冰室 午餐",
                    "source_account_id": match["id"],
                    "date": TODAY.isoformat(),
                    "currency": currency,
                    "amount": amount,
                    "category_id": card_case["expense_category"],
                    "tags": ["Daily Expenses"],
                    "sources": [{"provider": "gmail", "external_id": message["id"]}],
                }
            ]
        },
    }

    # A different notice for breakfast at the same merchant, price and date is
    # an independent purchase. A replay of the lunch notice is the same one.
    executor = build_command_executor(provider)
    row = command["parameters"]["rows"][0]
    breakfast = {
        **row,
        "description": "秋田冰室 早餐",
        "sources": [{"provider": "gmail", "external_id": "breakfast-notice"}],
    }
    await executor.execute({"commands": [{**command, "parameters": {"rows": [breakfast]}}]})

    async def purchases():
        async with session_scope() as db:
            return list(
                await db.scalars(
                    select(CurrentTransactionModel).where(
                        CurrentTransactionModel.ledger_id == card_case["ledger"]
                    )
                )
            )

    if mode == "manual":
        monkeypatch.setattr(
            command_service.settings, "proposal_store_backend", "postgres"
        )
        proposals = command_service.build_proposal_service(
            market_data_provider=provider
        )
        _, handlers = command_harness(proposals, market_data_provider=provider)
        response = await handlers["transaction.insert"](
            command["parameters"], actor=card_case["owner"], session_id="lunch"
        )
        group = response["proposal_group"]
        assert group["status"] == "pending"
        assert [entry.description for entry in await purchases()] == ["秋田冰室 早餐"]
        approved = await proposals.approve_all(
            group["group_id"],
            actor=card_case["owner"],
            expected_version=group["version"],
        )
        assert approved.status == "approved"
    else:
        runtime = NativeRuntime(session_id="lunch")

        receipt = await runtime.write({"commands": [command]}, executor)
        assert receipt["committed"]
        # Repeating a bank notice after a lost reply uses its source identity.
        await runtime.write({"commands": [command]}, executor)
        assert len(runtime.proofs) == 2

    assert sorted((entry.description, entry.amount) for entry in await purchases()) == [
        ("秋田冰室 午餐", Decimal("72.00")),
        ("秋田冰室 早餐", Decimal("72.00")),
    ]
