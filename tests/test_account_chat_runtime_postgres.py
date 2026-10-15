"""Production model/tool loop, proposal store and account writers on PostgreSQL.

Only provider output is scripted so every writable field is covered repeatably.
All test rows are rolled back; no application data is changed.
"""

import json
import os
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
)
from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from tests.support.responses import assistant_message_events
from vestry.agents.ledger.tools import (
    create_default_proposal_service,
    proposal_runtime_context,
)
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.ledger.db import ledger_unit_of_work_scope
from vestry.ledger.models import (
    AccountModel,
    AccountReconciliationModel,
    CreditCardProfileModel,
    LedgerModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.registry import create_tool_registry
from vestry.presentation.dependencies.auth import get_current_user
from vestry.presentation.dependencies.ledger import get_account_repository
from vestry.presentation.routers import accounts as accounts_router
from vestry.runtime.json_types import thaw_json_value
from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeToolEnd

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires PostgreSQL"
)


class ScriptedProvider:
    def __init__(self, calls):
        self.calls = calls
        self.turn = 0

    async def create(self, **_kwargs):
        self.turn += 1

        async def stream():
            if self.turn == 1:
                yield ResponseToolCall(
                    call_id="account-search",
                    tool_name="tool_search",
                    arguments=json.dumps(
                        {"query": " ".join({name for name, _ in self.calls})}
                    ),
                )
            elif self.turn == 2:
                for index, (name, args) in enumerate(self.calls):
                    version = "2" if name == "propose_account_change" else "1"
                    yield ResponseToolCall(
                        call_id=f"account-{index}",
                        tool_name="use_tool",
                        arguments=json.dumps(
                            {
                                "tool_ref": f"{name}@{version}",
                                "arguments": args,
                            }
                        ),
                    )
            else:
                for event in assistant_message_events("Review the account proposals."):
                    yield event
            yield ResponseCompleted(response_id=f"account-turn-{self.turn}", usage={})

        return stream()


@pytest.fixture
async def chat_case(monkeypatch):
    monkeypatch.setattr(
        "vestry.agents.ledger.tools.settings.proposal_store_backend", "postgres"
    )
    engine = create_async_engine(os.environ["VESTRY_TEST_POSTGRES_DSN"])
    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            async with AsyncSession(bind=connection, expire_on_commit=False) as db:
                owner = str(uuid4())
                with (
                    ledger_unit_of_work_scope(db),
                    ledger_owner_scope(owner),
                    proposal_runtime_context(session_id=str(uuid4()), actor=owner),
                ):
                    ledger = LedgerModel(
                        name="Chat runtime test",
                        owner_user_id=owner,
                        reporting_currency="HKD",
                    )
                    db.add(ledger)
                    await db.flush()
                    service = create_default_proposal_service(
                        market_data_provider=PROVIDER
                    )
                    registry = compile_tool_execution_snapshot(
                        create_tool_registry(
                            quant_agent=object(),
                            proposal_service=service,
                            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
                            market_data_provider=PROVIDER,
                            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
                        )
                    )

                    async def run(
                        calls,
                        *,
                        live_query=None,
                        effort=None,
                        provider_client=None,
                        expected_rejections=0,
                    ):
                        runtime_registry = registry.with_runtime_handlers(
                            {
                                **registry.handlers,
                                **build_runtime_tool_handlers(
                                    custom_tool_handlers={
                                        name: handler
                                        for name, handler in registry.handlers.items()
                                        if name
                                        in {
                                            "tool_search",
                                            "propose_account_change",
                                            "propose_account_reconciliation",
                                        }
                                    },
                                    tool_defs=registry.tool_defs,
                                    attribution_run=AttributionRun(
                                        run_id=str(uuid4()),
                                        session_id="account-runtime-test",
                                    ),
                                ),
                            }
                        )
                        client = provider_client or ScriptedProvider(calls)
                        model = "account-contract-replay"
                        instructions = None
                        if live_query:
                            from vestry.config import settings
                            from vestry.infrastructure.clients import deepseek_responses
                            from vestry.orchestrator.prompts.system import (
                                build_unified_system_prompt,
                            )

                            client = deepseek_responses.DeepSeekResponsesClient(
                                api_key=settings.deepseek_api_key, timeout=90
                            )
                            model = settings.deepseek_model
                            instructions = build_unified_system_prompt()
                        events = [
                            event
                            async for event in ModelToolLoop(
                                client=client,
                                tool_registry=runtime_registry,
                            ).run(
                                model=model,
                                instructions=instructions,
                                reasoning={"effort": effort} if effort else None,
                                max_tool_calls=15,
                                input=[
                                    {
                                        "role": "user",
                                        "content": live_query or "Change my accounts",
                                    }
                                ],
                                runtime_metadata={
                                    "session_id": "account-runtime-test",
                                    "actor": owner,
                                },
                            )
                        ]
                        if live_query:
                            await client.close()
                        results = [
                            thaw_json_value(event.output)
                            for event in events
                            if isinstance(event, RuntimeToolEnd)
                            and event.tool_name != "tool_search"
                            and (
                                not live_query
                                or "proposal_group" in thaw_json_value(event.output)
                            )
                        ]
                        assert len(results) == len(calls)
                        rejected = [r for r in results if r.get("error")]
                        assert len(rejected) == expected_rejections, rejected
                        for result in rejected:
                            assert result["error_code"] == "tool_input_contract_invalid"
                        results = [r for r in results if not r.get("error")]
                        groups = []
                        for result in results:
                            assert "proposal_group" in result, result
                            group = result["proposal_group"]
                            approved = await service.approve_all(
                                group["group_id"],
                                actor=owner,
                                expected_version=group["version"],
                            )
                            assert approved.status == "approved", approved
                            groups.append(approved)
                        return groups

                    yield (
                        db,
                        owner,
                        run,
                        LedgerAccountRepository(
                            owner_user_id=owner, market_data_provider=PROVIDER
                        ),
                    )
        finally:
            await transaction.rollback()
    await engine.dispose()


FIELD_CASES = [
    ("name", "Renamed"),
    ("currency_code", "USD"),
    ("account_type", "liability"),
    ("liquidity_class", "restricted"),
    ("debt_class", "mortgage"),
    ("opening_balance", "1234567890123.45"),
    ("opening_balance_as_of", "2026-01-02"),
    ("display_order", 7),
    ("include_net_worth", False),
    ("notes", "Changed"),
    ("card_network", "mastercard"),
    ("card_last4", "9876"),
    ("credit_card.issuer", "New issuer"),
    ("credit_card.credit_limit", "1234567890123.45"),
    ("credit_card.statement_day", 19),
    ("credit_card.payment_due_day", 20),
    ("credit_card.default_funding_account_id", "funding"),
    ("credit_card.repayment_behavior", "custom"),
    ("credit_card.apr", 18.75),
    ("credit_card.planned_monthly_payment", "100.25"),
]


@pytest.mark.parametrize("field,value", FIELD_CASES)
async def test_runtime_updates_each_writable_field(chat_case, field, value):
    db, _owner, run, repo = chat_case
    kind = (
        "credit_card"
        if field.startswith("credit_card.")
        else "liability"
        if field == "debt_class"
        else "asset"
    )
    current = await repo.create_account(
        name="Original",
        currency_code="HKD",
        account_type=kind,
        opening_balance_as_of=date(2026, 1, 1),
        notes="Keep",
        card_last4="1234",
        **(
            {
                "credit_card": {
                    "issuer": "Original issuer",
                    "credit_limit": Decimal("10000"),
                    "statement_day": 14,
                    "payment_due_day": 8,
                }
            }
            if kind == "credit_card"
            else {}
        ),
    )
    if value == "funding":
        value = (await repo.create_account(name="Funding", currency_code="HKD"))["id"]
    fields = (
        {"credit_card": {field.split(".")[1]: value}}
        if "." in field
        else {field: value}
    )
    await run(
        [
            (
                "propose_account_change",
                {"action": "update", "account_id": current["id"], "fields": fields},
            )
        ]
    )
    account = await repo.get_account_by_id(current["id"])
    mapped = {
        "account_type": "type",
    }
    actual = (
        account["credit_card"][field.split(".")[1]]
        if "." in field
        else getattr(await db.get(AccountModel, UUID(current["id"])), field)
        if field in {"opening_balance", "display_order"}
        else account[mapped.get(field, field)]
    )
    if field in (
        "opening_balance",
        "credit_card.credit_limit",
        "credit_card.planned_monthly_payment",
        "credit_card.apr",
    ):
        stored = await db.get(AccountModel, UUID(current["id"]))
        actual = (
            stored.opening_balance
            if field == "opening_balance"
            else getattr(
                (
                    await db.execute(
                        select(CreditCardProfileModel).where(
                            CreditCardProfileModel.account_id == UUID(current["id"])
                        )
                    )
                ).scalar_one(),
                field.split(".")[1],
            )
        )
        assert actual == Decimal(str(value))
    else:
        assert str(actual) == str(value)
    if field != "notes":
        assert account["notes"] == "Keep"
    if field != "card_last4":
        assert account["card_last4"] == "1234"


async def test_credit_card_http_requires_cycle_days_and_opens_exact_preview(chat_case):
    _db, owner, _run, repo = chat_case
    app = FastAPI()
    app.include_router(accounts_router.router, prefix="/accounts")
    app.dependency_overrides[get_current_user] = lambda: owner
    app.dependency_overrides[get_account_repository] = lambda: repo
    payload = {
        "name": "HSBC Visa",
        "currency_code": "HKD",
        "account_type": "credit_card",
        "card_network": "visa",
        "card_last4": "1234",
        "opening_balance": "123.45",
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://vestry.test"
    ) as client:
        for profile in (None, {}, {"statement_day": 31}, {"payment_due_day": 15}):
            response = await client.post(
                "/accounts/", json={**payload, "credit_card": profile}
            )
            assert response.status_code == 422, response.text
        assert await repo.get_account_identities() == []
        response = await client.post(
            "/accounts/",
            json={
                **payload,
                "credit_card": {"statement_day": 31, "payment_due_day": 15},
            },
        )
        assert response.status_code == 200, response.text
        account_id = response.json()["account"]["id"]
        preview = await client.get(f"/accounts/{account_id}/preview")
        assert preview.status_code == 200, preview.text
        saved = preview.json()["account"]
        assert saved["id"] == account_id
        assert saved["name"] == "HSBC Visa"
        assert saved["current_balance"] == -123.45
        assert saved["card_last4"] == "1234"
        assert saved["credit_card"]["statement_day"] == 31
        assert saved["credit_card"]["payment_due_day"] == 15
        for field in ("statement_day", "payment_due_day"):
            rejected = await client.put(
                f"/accounts/{account_id}",
                json={"name": "Must not be saved", "credit_card": {field: None}},
            )
            assert rejected.status_code == 400, rejected.text
        unchanged = await client.get(f"/accounts/{account_id}/preview")
        assert unchanged.json()["account"]["name"] == "HSBC Visa"
        assert unchanged.json()["account"]["credit_card"]["statement_day"] == 31
        assert unchanged.json()["account"]["credit_card"]["payment_due_day"] == 15


async def test_runtime_multi_card_add_update_delete(chat_case):
    _db, _owner, run, repo = chat_case
    await run(
        [
            (
                "propose_account_change",
                {
                    "action": "create",
                    "fields": {
                        "name": name,
                        "currency_code": "HKD",
                        "account_type": "credit_card",
                        "credit_card": {"statement_day": 14, "payment_due_day": 8},
                    },
                },
            )
            for name in ("Card A", "Card B")
        ]
    )
    cards = {a["name"]: a for a in await repo.list_accounts()}
    await run(
        [
            (
                "propose_account_change",
                {
                    "action": "update",
                    "account_id": cards[name]["id"],
                    "fields": {"name": name + " updated", "card_last4": last4},
                },
            )
            for name, last4 in [("Card A", "1111"), ("Card B", "2222")]
        ]
    )
    for name, last4 in [("Card A", "1111"), ("Card B", "2222")]:
        actual = await repo.get_account_by_id(cards[name]["id"])
        assert actual["name"] == name + " updated" and actual["card_last4"] == last4
    await run(
        [
            (
                "propose_account_change",
                {"action": "delete", "account_id": cards["Card B"]["id"]},
            )
        ]
    )
    assert await repo.get_account_by_id(cards["Card B"]["id"]) is None


async def test_runtime_credit_dates_preserve_closed_statement_and_reproject_open_cycle(
    chat_case,
):
    db, owner, run, repo = chat_case
    card = await repo.create_account(
        name="Dated card",
        currency_code="HKD",
        account_type="credit_card",
        opening_balance=Decimal("-1000"),
        opening_balance_as_of=date(2026, 9, 1),
        credit_card={"statement_day": 14, "payment_due_day": 8},
    )
    statements = CreditCardStatementRepository(owner_user_id=owner)
    stored = await db.get(AccountModel, UUID(card["id"]))
    stored.created_at = datetime(2026, 9, 1, tzinfo=UTC)
    await db.flush()
    before = await statements.list_statements(card["id"], as_of=date(2026, 10, 4))
    closed = {s["id"]: s for s in before if not s["is_open"]}
    assert closed
    await run(
        [
            (
                "propose_account_change",
                {
                    "action": "update",
                    "account_id": card["id"],
                    "fields": {
                        "credit_card": {"statement_day": 19, "payment_due_day": 20}
                    },
                },
            )
        ]
    )
    after = await statements.list_statements(card["id"], as_of=date(2026, 10, 4))
    for previous in closed.values():
        actual = next(s for s in after if s["id"] == previous["id"])
        for key in ("closing_date", "due_date", "statement_balance"):
            assert actual[key] == previous[key]
    upcoming = next(s for s in after if s["is_open"])
    assert upcoming["closing_date"] == "2026-10-19"
    assert upcoming["due_date"] == "2026-10-20"


async def test_runtime_balance_uses_existing_reconciliation_channel(chat_case):
    db, _owner, run, repo = chat_case
    account = await repo.create_account(
        name="Recon card",
        currency_code="HKD",
        opening_balance=Decimal("100.00"),
        opening_balance_as_of=date(2026, 1, 1),
    )
    await run(
        [
            (
                "propose_account_reconciliation",
                {
                    "items": [
                        {
                            "account_id": account["id"],
                            "target_balance": "150.25",
                            "date": "2026-10-04",
                        }
                    ],
                },
            )
        ]
    )
    actual = await repo.get_account_by_id(account["id"])
    assert Decimal(str(actual["current_balance"])) == Decimal("150.25")
    stored = await db.get(AccountModel, UUID(account["id"]))
    assert stored.opening_balance == Decimal("100.00")
    reconciliation = (
        await db.execute(
            select(AccountReconciliationModel).where(
                AccountReconciliationModel.account_id == stored.id
            )
        )
    ).scalar_one()
    assert reconciliation.trigger_source == "chat_account_reconciliation"


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_LIVE_DEEPSEEK"), reason="Opt-in real provider calls"
)
@pytest.mark.parametrize("effort", ["none", "high"])
async def test_live_deepseek_multi_card_and_balance_routing(chat_case, effort):
    _db, _owner, run, repo = chat_case
    account = await repo.create_account(
        name="Live routing account",
        currency_code="HKD",
        opening_balance=Decimal("100.00"),
        opening_balance_as_of=date(2026, 1, 1),
    )
    # Supply the exact, freshly read account snapshot; no financial user data is sent.
    query = f"""This is a synthetic account integration test.
The current, authenticated account snapshot has just been read:
{json.dumps(account, default=str)}.
Prepare proposals for these three changes, do not ask further questions:
1. Change the CURRENT balance of this account to HKD 150.25 today 2026-10-04.
Do not change its opening balance.
2. Add a new credit card called Live Card A, HKD, Visa, last four digits 1111,
credit limit 5000.25, statement day 14 and due day 8.
3. Add another credit card called Live Card B, HKD, Mastercard, last digits 2222,
credit limit 7000.75, statement day 19 and due day 20.
Use tool_search to discover account mutation tools and use_tool to prepare
 each proposal. Other tools are outside this test scope.
The supplied snapshot is authoritative; it is unnecessary to fetch it again.
Present the proposal tokens for approval."""
    groups = await run([None] * 3, live_query=query, effort=effort)
    assert sorted(g.kind for g in groups) == [
        "account_change",
        "account_change",
        "account_reconciliation",
    ]
    actual = await repo.get_account_by_id(account["id"])
    assert Decimal(str(actual["current_balance"])) == Decimal("150.25")
    cards = {a["name"]: a for a in await repo.list_accounts()}
    for name, last4, limit, day, due in [
        ("Live Card A", "1111", 5000.25, 14, 8),
        ("Live Card B", "2222", 7000.75, 19, 20),
    ]:
        card = cards[name]
        assert card["card_last4"] == last4
        assert card["credit_card"]["credit_limit"] == limit
        assert card["credit_card"]["statement_day"] == day
        assert card["credit_card"]["payment_due_day"] == due


async def test_runtime_create_card_with_seed_statement(chat_case):
    _db, owner, run, repo = chat_case
    await run(
        [
            (
                "propose_account_change",
                {
                    "action": "create",
                    "fields": {
                        "name": "Seeded card",
                        "currency_code": "HKD",
                        "account_type": "credit_card",
                        "opening_balance": "-1000.25",
                        "opening_balance_as_of": "2026-09-14",
                        "credit_card": {
                            "issuer": "Issuer",
                            "statement_day": 14,
                            "payment_due_day": 8,
                        },
                        "seed_statement": {
                            "statement_balance": "1000.25",
                            "minimum_due": "50.25",
                            "closing_date": "2026-09-14",
                            "due_date": "2026-10-08",
                        },
                    },
                },
            )
        ]
    )
    card = next(a for a in await repo.list_accounts() if a["name"] == "Seeded card")
    statements = await CreditCardStatementRepository(
        owner_user_id=owner
    ).list_statements(card["id"], as_of=date(2026, 10, 4))
    seeded = next(s for s in statements if s["closing_date"] == "2026-09-14")
    assert seeded["is_confirmed"]
    assert seeded["statement_balance"] == 1000.25
    assert seeded["minimum_payment_due"] == 50.25


async def test_runtime_clears_fields_without_overwriting_omitted_values(chat_case):
    _db, _owner, run, repo = chat_case
    card = await repo.create_account(
        name="Clear card",
        currency_code="HKD",
        account_type="credit_card",
        notes="Remove",
        card_last4="1234",
        credit_card={
            "issuer": "Remove",
            "credit_limit": Decimal("5000"),
            "statement_day": 14,
            "payment_due_day": 8,
        },
    )
    await run(
        [
            (
                "propose_account_change",
                {
                    "action": "update",
                    "account_id": card["id"],
                    "fields": {
                        "notes": None,
                        "card_last4": None,
                        "credit_card": {"issuer": None},
                    },
                },
            )
        ]
    )
    actual = await repo.get_account_by_id(card["id"])
    assert actual["notes"] is None and actual["card_last4"] is None
    assert actual["credit_card"]["issuer"] is None
    assert actual["credit_card"]["credit_limit"] == 5000
    assert actual["credit_card"]["statement_day"] == 14


async def test_missing_card_dates_can_be_completed_then_approved(chat_case):
    db, _owner, run, repo = chat_case
    fields = {
        "name": "Repairable card",
        "account_type": "credit_card",
        "currency_code": "HKD",
    }
    calls = [("propose_account_change", {"action": "create", "fields": fields})]

    class AskForDates(ScriptedProvider):
        async def create(self, **kwargs):
            if self.turn != 2:
                return await super().create(**kwargs)
            self.turn += 1
            # The provider receives useful repair instructions through use_tool.
            supplied = json.dumps(kwargs["input"])
            assert "$.fields.credit_card.statement_day" in supplied
            assert "$.fields.credit_card.payment_due_day" in supplied
            assert "temporarily unavailable" not in supplied
            assert not [
                a for a in await repo.list_accounts() if a["name"] == fields["name"]
            ]

            async def stream():
                for event in assistant_message_events(
                    "What are this card's statement day and payment due day?"
                ):
                    yield event
                yield ResponseCompleted(response_id="ask-card-dates", usage={})

            return stream()

    assert (
        await run(calls, provider_client=AskForDates(calls), expected_rejections=1)
        == []
    )
    # User supplies the missing facts; the next invocation uses the same path.
    fields = {**fields, "credit_card": {"statement_day": 14, "payment_due_day": 8}}
    groups = await run(
        [("propose_account_change", {"action": "create", "fields": fields})]
    )
    assert len(groups) == 1 and groups[0].status == "approved"
    cards = [a for a in await repo.list_accounts() if a["name"] == "Repairable card"]
    assert len(cards) == 1
    profile = await db.scalar(
        select(CreditCardProfileModel).where(
            CreditCardProfileModel.account_id == UUID(cards[0]["id"])
        )
    )
    assert profile.statement_day == 14 and profile.payment_due_day == 8
    foreign = LedgerAccountRepository(
        owner_user_id=str(uuid4()), market_data_provider=PROVIDER
    )
    assert await foreign.get_account_by_id(cards[0]["id"]) is None


@pytest.mark.parametrize("profile_fields", [None, {}, {"statement_day": 14}])
async def test_read_tools_keep_accounts_with_incomplete_card_calendar(
    chat_case, profile_fields
):
    from vestry.application.services.ledger_read_contract import (
        validate_ledger_read_tool_result,
    )
    from vestry.application.services.ledger_reads import LedgerReadService

    db, owner, _run, accounts = chat_case
    missing = AccountModel(
        ledger_id=UUID(await accounts.resolved_ledger_id()),
        name="Card awaiting dates",
        type="credit_card",
        currency="HKD",
        opening_balance=Decimal("-123.45"),
        opening_balance_as_of=date(2026, 9, 1),
    )
    db.add(missing)
    await db.flush()
    if profile_fields is not None:
        db.add(CreditCardProfileModel(account_id=missing.id, **profile_fields))
        await db.flush()
    reader = LedgerReadService(market_data_provider=PROVIDER, account_repo=accounts)
    statements = CreditCardStatementRepository(owner_user_id=owner)
    assert await statements.list_statements(str(missing.id)) == []
    summary = await reader.accounts_summary()
    validate_ledger_read_tool_result("ledger_accounts_read", summary)
    assert Decimal(str(summary["accounts"][0]["current_balance"])) == Decimal("-123.45")
    preview = await reader.card_statement_preview(account_id=str(missing.id))
    validate_ledger_read_tool_result("ledger_card_statement_read", preview)
    assert preview["cards"][0]["pending_statement"] is None
    payment = await reader.credit_card_payment_options(account_id=str(missing.id))
    validate_ledger_read_tool_result("ledger_credit_card_payment_options_read", payment)
    assert payment["availability"]["state"] == "unavailable"
    assert payment["cards"][0]["payable_statements"] == []
    scheduled = await accounts.create_account(
        name="Scheduled card",
        account_type="credit_card",
        currency_code="HKD",
        opening_balance=Decimal("-456.78"),
        opening_balance_as_of=date(2026, 9, 1),
        credit_card={"statement_day": 14, "payment_due_day": 8},
    )
    scheduled_row = await db.get(AccountModel, UUID(scheduled["id"]))
    scheduled_row.created_at = datetime(2026, 9, 1, tzinfo=UTC)
    await db.flush()
    upcoming = await reader.upcoming_payments(as_of=date(2026, 10, 4), horizon_days=45)
    validate_ledger_read_tool_result("ledger_upcoming_payments_read", upcoming)
    assert upcoming["availability"]["state"] == "partial"
    assert upcoming["obligations"]
    assert upcoming["availability"]["issues"][0]["source_id"] == str(missing.id)
    assert upcoming["availability"]["issues"][0]["code"] == "missing_card_schedule"
    assert upcoming["source_currency_totals"] == [
        {
            "source_type": "card_statement",
            "currency": "HKD",
            "payment_effect": "cash_payment",
            "amount": 456.78,
            "count": 1,
        }
    ]


@pytest.mark.parametrize("setup", ["create", "update", "undated", "legacy"])
async def test_zero_opening_balance_keeps_later_backdated_postings(chat_case, setup):
    from vestry.application.services.transaction_write import LedgerTransactionModule
    from vestry.ledger.services.account_balance import compute_account_balance_series

    db, owner, _run, repo = chat_case
    opening_date = date(2026, 6, 22)
    account = await repo.create_account(
        name="Zero opening regression",
        currency_code="HKD",
        opening_balance=Decimal("0"),
        opening_balance_as_of=opening_date if setup in {"create", "legacy"} else None,
    )
    if setup == "update":
        await repo.update_account(
            account["id"],
            opening_balance=Decimal("0"),
            opening_balance_as_of=opening_date,
        )
    stored = await db.get(AccountModel, UUID(account["id"]))
    if setup == "legacy":
        # Existing day-end snapshots retain their original meaning.
        stored.opening_balance_recorded_at = None
        await db.flush()
    elif setup != "undated":
        assert stored.opening_balance_recorded_at is not None
    module = LedgerTransactionModule(owner_user_id=owner, market_data_provider=PROVIDER)
    for kind, amount, day in [
        ("expense", "303.07", opening_date),
        ("income", "118.87", date(2026, 6, 23)),
    ]:
        await module.create(
            {
                "type": kind,
                "amount": amount,
                "currency": "HKD",
                "date": day,
                "source_account_id": account["id"],
                "description": "Synthetic regression",
            }
        )
    expected = Decimal("118.87") if setup == "legacy" else Decimal("-184.20")
    current = await repo.get_account_by_id(account["id"])
    assert Decimal(str(current["current_balance"])) == expected
    series = await compute_account_balance_series(
        session=db,
        ledger_id=stored.ledger_id,
        accounts=[stored],
        as_of_dates=[date(2026, 6, 23)],
    )
    assert series[date(2026, 6, 23)][stored.id] == expected


@pytest.mark.parametrize("nested", [False, True])
async def test_category_batch_approval_writes_all_reviewed_categories(
    chat_case, nested
):
    from vestry.agents.ledger.tools import create_ledger_proposal_tools
    from vestry.ledger.repositories.category import LedgerCategoryRepository

    _db, owner, _run, _repo = chat_case
    categories = LedgerCategoryRepository(owner_user_id=owner)
    parent = await categories.create(name="Parent") if nested else None
    service = create_default_proposal_service(market_data_provider=PROVIDER)
    _, handlers = create_ledger_proposal_tools(service, market_data_provider=PROVIDER)
    result = await handlers["propose_category_change"](
        {
            "changes": [
                {
                    "action": "create",
                    "name": name,
                    "parent_id": parent["id"] if parent else None,
                }
                for name in ["Dining", "Travel", "Peer payments"]
            ]
        },
        session_id="batch-regression",
        actor=owner,
    )
    group = result["proposal_group"]
    assert len(await categories.list_categories()) == int(nested)
    approved = await service.approve_all(
        group["group_id"], actor=owner, expected_version=group["version"]
    )
    assert approved.status == "approved", approved
    assert len(approved.items) == 3
    assert len(await categories.list_categories()) == 3 + int(nested)
